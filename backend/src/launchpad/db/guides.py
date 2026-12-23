"""Publishing and reading guides."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.guide import Guide, Origin
from .tables import GuideRow, GuideVersion, Provider


def card_for(guide: Guide) -> dict[str, Any]:
    """What the directory shows, taken from the guide's default path."""
    path = guide.path(guide.default_path)
    return {
        "name": guide.provider.name,
        "domain": guide.provider.domain,
        "category": guide.provider.category,
        "summary": guide.provider.summary,
        "aliases": guide.provider.aliases,
        "oauth_support": guide.provider.oauth_support,
        "verdict": guide.verdict,
        "path_name": path.name,
        "paths": len(guide.paths),
        "review": path.facts.review.value,
        "assessment": path.assessment.model_dump(mode="json", exclude={"dimensions"}),
        "timeline": path.timeline.model_dump(mode="json"),
        "verification": guide.provenance.summary.model_dump(),
        "generated_at": guide.provenance.generated_at.isoformat(),
        "complete": guide.provenance.complete,
    }


def _digest(content: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


async def publish(session: AsyncSession, guide: Guide, run_id: uuid.UUID | None = None) -> str:
    """Save a new version and return the guide's slug. Publishing the same content is a no-op."""
    profile = guide.provider
    # Two runs can finish the same app together. One at a time per slug, until commit.
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(profile.slug))))
    provider_id = await session.scalar(
        insert(Provider)
        .values(
            id=uuid.uuid4(),
            slug=profile.slug,
            domain=profile.domain,
            name=profile.name,
            category=profile.category,
            aliases=profile.aliases,
        )
        .on_conflict_do_update(
            index_elements=[Provider.slug],
            set_={"name": profile.name, "domain": profile.domain, "aliases": profile.aliases},
        )
        .returning(Provider.id)
    )
    origin = guide.provenance.origin
    slug = await _slug_for(session, profile.slug, provider_id, origin)
    row = await session.scalar(select(GuideRow).where(GuideRow.slug == slug).with_for_update())
    content = guide.model_dump(mode="json")
    digest = _digest(content)
    assessment = guide.path(guide.default_path).assessment
    if row is None:
        row = GuideRow(
            provider_id=provider_id,
            slug=slug,
            origin=origin,
            current_version=0,
            card={},
            score_low=0,
            score_high=0,
        )
        session.add(row)
        await session.flush()
    else:
        current = await session.scalar(
            select(GuideVersion.content_hash).where(
                GuideVersion.guide_id == row.id, GuideVersion.version == row.current_version
            )
        )
        if current == digest:
            return slug
    row.current_version += 1
    row.origin = origin
    row.card = card_for(guide)
    row.score_low, row.score_high = assessment.score_low, assessment.score_high
    session.add(
        GuideVersion(
            guide_id=row.id,
            version=row.current_version,
            run_id=run_id,
            content=content,
            content_hash=digest,
        )
    )
    await session.flush()
    return slug


async def _slug_for(
    session: AsyncSession, wanted: str, provider_id: uuid.UUID | None, origin: Origin
) -> str:
    """The address a guide lives at.

    A reviewed guide takes over the link of the live one it replaces, so shared links improve. The
    other way round, a live run gets its own address and never replaces a reviewed guide.
    """
    for candidate in (wanted, f"{wanted}-live", *(f"{wanted}-{n}" for n in range(2, 50))):
        row = await session.scalar(select(GuideRow).where(GuideRow.slug == candidate))
        same = row is not None and row.provider_id == provider_id
        if row is None or (same and (row.origin == origin or origin is Origin.CURATED)):
            return candidate
    return f"{wanted}-{uuid.uuid4().hex[:8]}"


async def list_guides(session: AsyncSession) -> Sequence[GuideRow]:
    result = await session.scalars(
        select(GuideRow).order_by(GuideRow.origin, GuideRow.updated_at.desc()).limit(300)
    )
    return result.all()


async def get_guide(
    session: AsyncSession, slug: str, version: int | None = None
) -> tuple[GuideRow, GuideVersion] | None:
    row = await session.scalar(select(GuideRow).where(GuideRow.slug == slug))
    if row is None:
        return None
    found = await session.scalar(
        select(GuideVersion).where(
            GuideVersion.guide_id == row.id,
            GuideVersion.version == (version or row.current_version),
        )
    )
    return (row, found) if found else None


async def find_existing(session: AsyncSession, query: str) -> GuideRow | None:
    """A guide whose name, alias, slug or domain is what the developer typed."""
    term = query.strip().lower().removeprefix("https://").removeprefix("http://")
    term = term.removeprefix("www.").split("/", 1)[0]
    if not term:
        return None
    statement = (
        select(GuideRow)
        .join(Provider)
        .where(
            or_(
                GuideRow.slug == term.replace(" ", "-"),
                func.lower(Provider.name) == term,
                Provider.domain == term,
                Provider.aliases.contains([term]),
            )
        )
        .order_by(GuideRow.origin, GuideRow.updated_at.desc())
        .limit(1)
    )
    return await session.scalar(statement)
