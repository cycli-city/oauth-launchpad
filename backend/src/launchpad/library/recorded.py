"""A real research run saved to disk, so it can be stepped through where live research is off.

It is a copy of what the run stored: its events, stages, sources and claims, and the guide it
published. Page texts are left out, because they belong to the sites they came from.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import runs
from ..db.guides import get_guide, publish
from ..db.tables import (
    EvidenceClaim,
    NodeExecution,
    ResearchEvent,
    ResearchRun,
    RunStatus,
    SourceDocument,
)
from ..domain.evidence import Claim, Source, Strict
from ..domain.guide import Guide

RECORDED = Path(__file__).parent / "data" / "runs"


class RecordedNode(Strict):
    node: str
    status: str
    attempts: int
    usage: dict[str, Any] | None
    started_at: datetime | None
    finished_at: datetime | None


class RecordedEvent(Strict):
    seq: int
    type: str
    node: str | None
    data: dict[str, Any]
    at: datetime


class RecordedRun(Strict):
    id: uuid.UUID
    query: str
    usage: dict[str, Any]
    profile: dict[str, Any]
    created_at: datetime
    started_at: datetime
    finished_at: datetime
    nodes: list[RecordedNode]
    events: list[RecordedEvent]
    sources: list[Source]
    claims: list[Claim]
    guide: Guide


async def record(session: AsyncSession, run_id: uuid.UUID) -> RecordedRun:
    run = await session.get_one(ResearchRun, run_id)
    if run.status != RunStatus.SUCCEEDED or run.guide_slug is None or run.finished_at is None:
        raise ValueError("only a run that finished with a complete guide can be recorded")
    found = await get_guide(session, run.guide_slug)
    assert found is not None
    guide = Guide.model_validate(found[1].content)
    guide.provenance.model = None
    events = await runs.events_after(session, run_id, 0, limit=5000)
    # The clock starts at the last pick-up, as it does for any run that was continued.
    began = max(e.at for e in events if e.type in {"run.started", "run.resumed"})
    documents = await session.scalars(
        select(SourceDocument.meta).where(SourceDocument.run_id == run_id)
    )
    claims = await session.scalars(
        select(EvidenceClaim.payload).where(EvidenceClaim.run_id == run_id)
    )
    return RecordedRun(
        id=run.id,
        query=run.query,
        usage=run.usage,
        profile=run.profile or {},
        created_at=run.created_at,
        started_at=began,
        finished_at=run.finished_at,
        nodes=[
            RecordedNode(
                node=n.node,
                status=n.status,
                attempts=n.attempts,
                usage=n.usage,
                started_at=n.started_at,
                finished_at=n.finished_at,
            )
            for n in await runs.get_nodes(session, run_id)
        ],
        events=[
            RecordedEvent(seq=e.seq, type=e.type, node=e.node, data=e.data, at=e.at) for e in events
        ],
        sources=[Source.model_validate(m) for m in documents],
        claims=[Claim.model_validate(p) for p in claims],
        guide=guide,
    )


async def replay(session: AsyncSession, recorded: RecordedRun) -> bool:
    """Store a recorded run and its guide. Does nothing if the run is already there."""
    if await session.get(ResearchRun, recorded.id) is not None:
        return False
    run = ResearchRun(
        id=recorded.id,
        query=recorded.query,
        target_key=f"recorded:{recorded.id}",
        client_hash="recorded",
        status=RunStatus.SUCCEEDED,
        pickups=1,
        usage=recorded.usage,
        profile=recorded.profile,
        created_at=recorded.created_at,
        started_at=recorded.started_at,
        finished_at=recorded.finished_at,
    )
    session.add(run)
    await session.flush()
    session.add_all(NodeExecution(run_id=run.id, **n.model_dump()) for n in recorded.nodes)
    session.add_all(ResearchEvent(run_id=run.id, **e.model_dump()) for e in recorded.events)
    session.add_all(
        SourceDocument(
            run_id=run.id,
            key=s.id,
            url=s.url,
            kind=s.kind,
            tier=int(s.tier),
            meta=s.model_dump(mode="json"),
            content="",
        )
        for s in recorded.sources
    )
    session.add_all(
        EvidenceClaim(
            run_id=run.id,
            key=c.id,
            topic=c.topic,
            status=c.status,
            confidence=c.confidence,
            statement=c.statement,
            payload=c.model_dump(mode="json"),
        )
        for c in recorded.claims
    )
    run.guide_slug = await publish(session, recorded.guide, run.id)
    return True


def load_recorded(folder: Path = RECORDED) -> list[RecordedRun]:
    return [RecordedRun.model_validate_json(p.read_text()) for p in sorted(folder.glob("*.json"))]
