"""The run queue and its audit trail, on Postgres alone.

`FOR UPDATE SKIP LOCKED` gives competing workers distinct runs, and an expiring lease hands a dead
worker's run to another one. That covers what a separate broker would be used for here, with one
less service to operate and the queue in the same transaction as the data.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.evidence import Claim, Source
from .session import SessionFactory
from .tables import (
    ACTIVE_STATUSES,
    EvidenceClaim,
    NodeExecution,
    NodeStatus,
    ResearchEvent,
    ResearchRun,
    RunStatus,
    SourceDocument,
)

# A run that keeps killing its worker must not be handed out for ever.
MAX_PICKUPS = 3
# Long enough for a reviewer's added pages to be fetched before the worker takes over.
REVIEW_LEASE = timedelta(minutes=5)


def now() -> datetime:
    return datetime.now(UTC)


async def create_run(
    session: AsyncSession,
    *,
    query: str,
    target_key: str,
    client_hash: str,
    idempotency_key: str | None,
) -> tuple[ResearchRun, bool]:
    """Queue a run, or return the one already covering this request. Second value: is it new?"""
    if idempotency_key:
        same = await session.scalar(
            select(ResearchRun).where(ResearchRun.idempotency_key == idempotency_key)
        )
        if same is not None:
            return same, False
    run = ResearchRun(
        query=query,
        target_key=target_key,
        client_hash=client_hash,
        idempotency_key=idempotency_key,
        status=RunStatus.QUEUED,
    )
    try:
        async with session.begin_nested():
            session.add(run)
    except IntegrityError:
        # Lost a race, or someone is already researching this app: join that run.
        existing = await session.scalar(
            select(ResearchRun).where(
                or_(
                    and_(
                        ResearchRun.target_key == target_key,
                        ResearchRun.status.in_(ACTIVE_STATUSES),
                    ),
                    and_(
                        ResearchRun.idempotency_key.is_not(None),
                        ResearchRun.idempotency_key == idempotency_key,
                    ),
                )
            )
        )
        if existing is None:
            raise
        return existing, False
    return run, True


async def usage_counts(session: AsyncSession, client_hash: str) -> tuple[int, int, int]:
    """(this client's runs in the last hour, all runs in the last day, active runs)."""
    current = now()
    count = func.count()
    row = (
        await session.execute(
            select(
                count.filter(
                    ResearchRun.client_hash == client_hash,
                    ResearchRun.created_at > current - timedelta(hours=1),
                ),
                count.filter(ResearchRun.created_at > current - timedelta(days=1)),
                count.filter(ResearchRun.status.in_(ACTIVE_STATUSES)),
            ).select_from(ResearchRun)
        )
    ).one()
    return row[0], row[1], row[2]


async def claim_next(sessions: SessionFactory, owner: str, lease: timedelta) -> uuid.UUID | None:
    """Take the oldest run that is queued or whose worker has gone quiet."""
    async with sessions.begin() as session:
        run = await session.scalar(
            select(ResearchRun)
            .where(
                or_(
                    ResearchRun.status == RunStatus.QUEUED,
                    and_(
                        ResearchRun.status == RunStatus.RUNNING,
                        ResearchRun.lease_expires_at < now(),
                    ),
                )
            )
            .order_by(ResearchRun.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if run is None:
            return None
        if run.pickups >= MAX_PICKUPS:
            run.status = RunStatus.FAILED
            run.error = "The research was interrupted too many times."
            run.finished_at = now()
            return None
        run.status = RunStatus.RUNNING
        run.lease_owner = owner
        run.lease_expires_at = now() + lease
        run.pickups += 1
        run.started_at = run.started_at or now()
        return run.id


async def heartbeat(
    sessions: SessionFactory, run_id: uuid.UUID, owner: str, lease: timedelta
) -> tuple[bool, bool]:
    """Extend the lease. Returns (still ours, cancellation requested)."""
    async with sessions.begin() as session:
        row = (
            await session.execute(
                update(ResearchRun)
                .where(ResearchRun.id == run_id, ResearchRun.lease_owner == owner)
                .where(ResearchRun.status == RunStatus.RUNNING)
                .values(lease_expires_at=now() + lease)
                .returning(ResearchRun.cancel_requested)
            )
        ).one_or_none()
        return (row is not None, bool(row and row[0]))


async def release(sessions: SessionFactory, run_id: uuid.UUID, owner: str) -> None:
    """Hand a run back on shutdown so another worker resumes it at once, without a penalty."""
    async with sessions.begin() as session:
        await session.execute(
            update(ResearchRun)
            .where(ResearchRun.id == run_id, ResearchRun.lease_owner == owner)
            .where(ResearchRun.status == RunStatus.RUNNING)
            .values(
                status=RunStatus.QUEUED,
                lease_owner=None,
                lease_expires_at=None,
                pickups=func.greatest(ResearchRun.pickups - 1, 0),
            )
        )


async def request_cancel(session: AsyncSession, run_id: uuid.UUID) -> ResearchRun | None:
    run = await session.get(ResearchRun, run_id, with_for_update=True)
    if run is None or run.status not in ACTIVE_STATUSES:
        return run
    run.cancel_requested = True
    if run.status == RunStatus.QUEUED:
        run.status = RunStatus.CANCELLED
        run.finished_at = now()
    return run


RESUMABLE = (RunStatus.FAILED, RunStatus.CANCELLED)


async def resume_run(session: AsyncSession, run_id: uuid.UUID) -> ResearchRun | None:
    """Queue a stopped run again. Finished stages keep their results; the rest are done over.

    A verification stage that ended with unread claims counts as unfinished: it picks up the claims
    it missed and leaves the others alone.
    """
    run = await session.get(ResearchRun, run_id, with_for_update=True)
    if run is None or run.status not in RESUMABLE:
        return run
    for node in await get_nodes(session, run_id):
        unread = node.node == "verify" and (node.output or {}).get("unread", 0) > 0
        if node.status != NodeStatus.SUCCEEDED or unread:
            await session.delete(node)
    run.status = RunStatus.QUEUED
    run.pickups = 1
    run.cancel_requested = False
    run.error = None
    # The clock starts again: the time it lay stopped was not spent on research.
    run.started_at = None
    run.finished_at = None
    run.lease_owner = None
    run.lease_expires_at = None
    await session.flush()
    return run


async def finish_run(
    session: AsyncSession, run_id: uuid.UUID, owner: str, status: RunStatus, **values: Any
) -> bool:
    """Close a run, but only if this worker still holds it."""
    done = await session.execute(
        update(ResearchRun)
        .where(ResearchRun.id == run_id, ResearchRun.lease_owner == owner)
        .values(status=status, finished_at=now(), lease_expires_at=None, **values)
        .returning(ResearchRun.id)
    )
    return done.scalar_one_or_none() is not None


async def save_node(session: AsyncSession, run_id: uuid.UUID, node: str, **values: Any) -> None:
    statement = insert(NodeExecution).values(run_id=run_id, node=node, **values)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[NodeExecution.run_id, NodeExecution.node], set_=values
        )
    )


async def get_nodes(session: AsyncSession, run_id: uuid.UUID) -> Sequence[NodeExecution]:
    result = await session.scalars(select(NodeExecution).where(NodeExecution.run_id == run_id))
    return result.all()


async def events_after(
    session: AsyncSession, run_id: uuid.UUID, seq: int, limit: int = 500
) -> Sequence[ResearchEvent]:
    result = await session.scalars(
        select(ResearchEvent)
        .where(ResearchEvent.run_id == run_id, ResearchEvent.seq > seq)
        .order_by(ResearchEvent.seq)
        .limit(limit)
    )
    return result.all()


class RunStore:
    """Writes a run's findings as they happen. Implements the workspace's `Store`."""

    def __init__(self, sessions: SessionFactory, run_id: uuid.UUID) -> None:
        self._sessions = sessions
        self._run_id = run_id

    async def save_source(self, source: Source, text: str) -> None:
        values = {
            "url": source.url,
            "kind": source.kind,
            "tier": int(source.tier),
            "meta": source.model_dump(mode="json"),
            # Postgres text cannot hold NUL, and some pages contain one.
            "content": text.replace("\x00", ""),
        }
        async with self._sessions.begin() as session:
            await session.execute(
                insert(SourceDocument)
                .values(run_id=self._run_id, key=source.id, **values)
                .on_conflict_do_update(
                    index_elements=[SourceDocument.run_id, SourceDocument.key], set_=values
                )
            )

    async def save_claims(self, claims: Sequence[Claim]) -> None:
        async with self._sessions.begin() as session:
            for claim in claims:
                values = {
                    "topic": claim.topic,
                    "status": claim.status,
                    "confidence": claim.confidence,
                    "statement": claim.statement,
                    "payload": claim.model_dump(mode="json"),
                }
                await session.execute(
                    insert(EvidenceClaim)
                    .values(run_id=self._run_id, key=claim.id, **values)
                    .on_conflict_do_update(
                        index_elements=[EvidenceClaim.run_id, EvidenceClaim.key], set_=values
                    )
                )

    async def load(self) -> tuple[dict[str, Source], dict[str, str], dict[str, Claim]]:
        """What an earlier attempt already found, for resuming."""
        async with self._sessions() as session:
            documents = await session.scalars(
                select(SourceDocument).where(SourceDocument.run_id == self._run_id)
            )
            sources: dict[str, Source] = {}
            texts: dict[str, str] = {}
            for document in sorted(documents, key=lambda d: int(d.key[1:])):
                sources[document.key] = Source.model_validate(document.meta)
                texts[document.key] = document.content
            rows = await session.scalars(
                select(EvidenceClaim).where(EvidenceClaim.run_id == self._run_id)
            )
            claims = {
                row.key: Claim.model_validate(row.payload)
                for row in sorted(rows, key=lambda r: int(r.key[1:]))
            }
        return sources, texts, claims
