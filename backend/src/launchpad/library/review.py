"""An editor's review of agent research, applied on top of it.

A review file adds evidence, drops findings and tells the writer what to cover. Added evidence goes
through the same gates as an agent's: an official page is fetched and its quote located, and a
first-hand account can never become provider policy.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

from pydantic import Field
from sqlalchemy import select

from ..agents.workspace import Workspace
from ..db import runs
from ..db.session import SessionFactory
from ..db.tables import (
    EvidenceClaim,
    NodeExecution,
    NodeStatus,
    ResearchRun,
    RunStatus,
    SourceDocument,
)
from ..domain.evidence import (
    Citation,
    Claim,
    ClaimStatus,
    Modality,
    Source,
    SourceKind,
    SourceTier,
    Strict,
    Topic,
)
from ..domain.guide import ProviderProfile
from ..domain.verification import structural_gates
from ..net.fetcher import Fetcher
from .bundle import Correction

REVIEWS = Path(__file__).parent / "reviews"
KEPT_NODES = ("identify", "discover", "docs", "approval", "probe")


class AddedClaim(Strict):
    topic: Topic
    statement: str
    modality: Modality = Modality.INFORMATIONAL
    url: str
    quote: str
    value: str | None = None
    applies_to: str | None = None


class FirstHandClaim(Strict):
    topic: Topic
    statement: str
    account: str


class FirstHand(Strict):
    """What someone went through themselves. Shown as one team's experience, never as a rule."""

    title: str
    on: date
    claims: list[FirstHandClaim]


class Review(Strict):
    on: date
    corrections: list[Correction] = Field(default_factory=list)
    # Pages to read again. A quote is only accepted from a page this run has retrieved.
    add: list[AddedClaim] = Field(default_factory=list)
    first_hand: list[FirstHand] = Field(default_factory=list)
    # Statements to remove, matched on how they start.
    drop: list[str] = Field(default_factory=list)
    # Set when the checks were answered by something other than the provider.
    drop_probes: bool = False
    # Run the metadata and endpoint checks again as part of the review.
    probe_again: bool = False
    aliases: list[str] = Field(default_factory=list)
    profile: dict[str, Any] = Field(default_factory=dict)
    # What the writer should cover or change. Guidance on shape; facts still need claims.
    brief: str = ""


def load_review(name: str) -> Review:
    return Review.model_validate_json((REVIEWS / f"{name}.json").read_text())


async def clone_for_review(
    sessions: SessionFactory, source_run: uuid.UUID, review: Review, *, owner: str
) -> uuid.UUID:
    """Copy a run's research into a new run that starts at verification. The original is kept."""
    new_id = uuid.uuid4()
    async with sessions.begin() as session:
        old = await session.get_one(ResearchRun, source_run)
        session.add(
            ResearchRun(
                id=new_id,
                query=old.query,
                target_key=f"review:{new_id}",
                client_hash="cli",
                status=RunStatus.RUNNING,
                lease_owner=owner,
                lease_expires_at=runs.now() + runs.REVIEW_LEASE,
                pickups=1,
                started_at=runs.now(),
                profile=old.profile,
            )
        )
        await session.flush()
        for node in await session.scalars(
            select(NodeExecution).where(NodeExecution.run_id == source_run)
        ):
            if node.node not in KEPT_NODES or node.status != NodeStatus.SUCCEEDED:
                continue
            if node.node in {"discover", "probe"} and review.probe_again:
                continue
            output = dict(node.output or {})
            if node.node == "identify":
                profile = {**output["profile"], **review.profile, "aliases": review.aliases}
                output = {**output, "profile": profile, "editor_brief": review.brief}
            if node.node in {"discover", "probe"} and review.drop_probes:
                output["observations"] = []
            await runs.save_node(
                session,
                new_id,
                node.node,
                status=node.status,
                attempts=node.attempts,
                output=output,
                started_at=node.started_at,
                finished_at=node.finished_at,
            )
        dropped_sources: set[str] = set()
        for document in await session.scalars(
            select(SourceDocument).where(SourceDocument.run_id == source_run)
        ):
            stale = review.drop_probes or review.probe_again
            if stale and document.kind == SourceKind.PROBE:
                dropped_sources.add(document.key)
                continue
            session.add(
                SourceDocument(
                    run_id=new_id,
                    key=document.key,
                    url=document.url,
                    kind=document.kind,
                    tier=document.tier,
                    meta=document.meta,
                    content=document.content,
                )
            )
        for row in await session.scalars(
            select(EvidenceClaim).where(EvidenceClaim.run_id == source_run)
        ):
            claim = Claim.model_validate(row.payload)
            if any(claim.statement.startswith(start) for start in review.drop):
                continue
            if any(c.source_id in dropped_sources for c in claim.citations):
                continue
            session.add(
                EvidenceClaim(
                    run_id=new_id,
                    key=row.key,
                    topic=row.topic,
                    status=row.status,
                    confidence=row.confidence,
                    statement=row.statement,
                    payload=row.payload,
                )
            )
    return new_id


async def add_evidence(ws: Workspace, review: Review) -> list[str]:
    """Record the reviewer's evidence. Returns what the gates refused."""
    refused: list[str] = []
    for item in review.add:
        ws.known.add(item.url.rstrip("/").lower())
        source = await ws.visit(item.url)
        saved = await ws.record(
            Claim(
                id="pending",
                topic=item.topic,
                statement=item.statement,
                modality=item.modality,
                citations=[Citation(source_id=source.id, quote=item.quote)],
                value=item.value,
                applies_to=item.applies_to,
                recorded_by="reviewer",
            )
        )
        if saved.status is ClaimStatus.REJECTED:
            refused.append(f"{item.statement} ({saved.checks[-1].detail})")
    for account in review.first_hand:
        source = Source(
            id=ws.next_source_id(),
            url="first-hand",
            title=account.title,
            kind=SourceKind.FIRST_HAND,
            tier=SourceTier.COMMUNITY,
            retrieved_at=datetime.combine(account.on, time(), UTC),
            via="first_hand",
        )
        await ws.add_source(source, "\n\n".join(c.account for c in account.claims))
        for claim in account.claims:
            saved = await ws.record(
                Claim(
                    id="pending",
                    topic=claim.topic,
                    statement=claim.statement,
                    citations=[Citation(source_id=source.id, quote=claim.account)],
                    recorded_by="reviewer",
                )
            )
            if saved.status is ClaimStatus.REJECTED:
                refused.append(f"{claim.statement} ({saved.checks[-1].detail})")
    return refused


def reset_claims(ws: Workspace) -> None:
    """Forget earlier verdicts, so every claim is read again from nothing."""
    for key, claim in ws.claims.items():
        if claim.status is ClaimStatus.OBSERVED:
            continue
        blank = claim.model_copy(update={"checks": [], "status": ClaimStatus.UNVERIFIED})
        ws.claims[key] = structural_gates(blank, ws.sources, ws.texts)


async def prepare(
    sessions: SessionFactory, fetcher: Fetcher, run_id: uuid.UUID, review: Review
) -> list[str]:
    store = runs.RunStore(sessions, run_id)
    sources, texts, claims = await store.load()

    async def quiet(kind: str, data: dict[str, Any], node: str | None = None) -> None:
        return None

    async with sessions() as session:
        nodes = {n.node: n.output or {} for n in await runs.get_nodes(session, run_id)}
    ws = Workspace(
        query="",
        fetcher=fetcher,
        emit=quiet,
        store=store,
        sources=sources,
        texts=texts,
        claims=claims,
        profile=ProviderProfile.model_validate(nodes["identify"]["profile"]),
        max_pages=200,
    )
    reset_claims(ws)
    await store.save_claims(list(ws.claims.values()))
    return await add_evidence(ws, review)
