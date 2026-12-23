from datetime import UTC, datetime

from launchpad.domain.evidence import (
    Citation,
    Claim,
    ClaimStatus,
    Confidence,
    Modality,
    Source,
    SourceKind,
    SourceTier,
    Topic,
)

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def source(id="s1", tier=SourceTier.OFFICIAL, kind=SourceKind.DOCUMENTATION, url=None):
    return Source(
        id=id,
        url=url or f"https://docs.acme.com/{id}",
        title=id,
        kind=kind,
        tier=tier,
        retrieved_at=NOW,
    )


def claim(
    id="c1",
    statement="Apps must be reviewed.",
    quote="Apps must be reviewed before launch.",
    source_id="s1",
    status=ClaimStatus.UNVERIFIED,
    topic=Topic.REVIEW_REQUIREMENT,
    modality=Modality.REQUIRED,
    **extra,
):
    return Claim(
        id=id,
        topic=topic,
        statement=statement,
        modality=modality,
        citations=[Citation(source_id=source_id, quote=quote)],
        status=status,
        **extra,
    )


def verified(id, **extra):
    return claim(id, status=ClaimStatus.VERIFIED, confidence=Confidence.HIGH, **extra)
