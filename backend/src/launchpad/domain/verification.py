"""Deterministic verification gates.

Order matters. Structural gates run first and need no model: does the source exist, is the quote
really in it, are the claim's numbers in the quote, may this kind of source state policy at all.
Only claims that survive are worth an independent model's judgement on meaning (`apply_verdict`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from enum import StrEnum
from urllib.parse import urlsplit

from .evidence import (
    POLICY_MODALITIES,
    SINGLE_VALUED_TOPICS,
    Check,
    Citation,
    Claim,
    ClaimStatus,
    Confidence,
    Modality,
    QuoteMatch,
    Source,
    SourceKind,
    SourceTier,
)
from .quotes import durations_in, locate, numbers_in


class Verdict(StrEnum):
    SUPPORTED = "supported"
    PARTIAL = "partial"
    CONTRADICTED = "contradicted"
    NOT_SUPPORTED = "not_supported"


_PROBE_LIKE = frozenset({SourceKind.PROBE, SourceKind.FIRST_HAND})


def _best_tier(claim: Claim, sources: Mapping[str, Source]) -> SourceTier | None:
    tiers = [sources[c.source_id].tier for c in claim.citations if c.source_id in sources]
    return min(tiers) if tiers else None


def anchor_citations(
    claim: Claim, sources: Mapping[str, Source], texts: Mapping[str, str]
) -> Claim:
    """Gate 1 and 2: keep only citations whose source exists and whose quote is in its text."""
    kept: list[Citation] = []
    problems: list[str] = []
    for citation in claim.citations:
        source = sources.get(citation.source_id)
        if source is None:
            problems.append(f"{citation.source_id} was never retrieved")
            continue
        if source.kind in _PROBE_LIKE:
            kept.append(citation.model_copy(update={"match": QuoteMatch.NOT_APPLICABLE}))
            continue
        text = texts.get(citation.source_id)
        if text is None:
            problems.append(f"no stored text for {citation.source_id}")
            continue
        result = locate(citation.quote, text)
        if result.match is QuoteMatch.NOT_FOUND:
            problems.append(f"quote not found in {citation.source_id}")
            continue
        kept.append(Citation(source_id=citation.source_id, quote=result.text, match=result.match))
    check = Check(
        gate="quote_anchored",
        passed=bool(kept),
        detail="; ".join(problems)
        if problems
        else f"{len(kept)} quote(s) located in the retrieved text",
    )
    update: dict[str, object] = {"citations": kept, "checks": [*claim.checks, check]}
    if not kept:
        update |= {"status": ClaimStatus.REJECTED, "confidence": Confidence.LOW}
    return claim.model_copy(update=update)


def check_numbers(claim: Claim) -> Claim:
    """Gate 3: a duration or figure in the claim must appear in what it cites."""
    if claim.status is ClaimStatus.REJECTED:
        return claim
    quoted = " ".join(c.quote for c in claim.citations)
    missing_durations = durations_in(claim.statement) - durations_in(quoted)
    missing_numbers = numbers_in(claim.statement) - numbers_in(quoted)
    if missing_durations:
        detail = "states " + ", ".join(sorted(f"{n} {u}" for n, u in missing_durations))
        detail += ", which no cited quote contains"
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "confidence": Confidence.LOW,
                "checks": [
                    *claim.checks,
                    Check(gate="figures_in_quote", passed=False, detail=detail),
                ],
            }
        )
    # Bare numbers are often version or spec names ("OAuth 2.0"), so they lower trust, not status.
    passed = not missing_numbers
    detail = (
        "every figure appears in the quote"
        if passed
        else "not in the quote: " + ", ".join(sorted(missing_numbers))
    )
    return claim.model_copy(
        update={
            "checks": [*claim.checks, Check(gate="figures_in_quote", passed=passed, detail=detail)]
        }
    )


def check_authority(claim: Claim, sources: Mapping[str, Source]) -> Claim:
    """Gate 4: only official sources may establish what a provider requires."""
    if claim.status is ClaimStatus.REJECTED:
        return claim
    tier = _best_tier(claim, sources)
    if tier is None or tier <= SourceTier.OFFICIAL_SECONDARY:
        return claim.model_copy(
            update={
                "checks": [
                    *claim.checks,
                    Check(gate="authority", passed=True, detail="backed by an official source"),
                ]
            }
        )
    update: dict[str, object] = {"status": ClaimStatus.REPORTED}
    detail = "no official source; shown as reported"
    if claim.modality in POLICY_MODALITIES:
        update["modality"] = Modality.INFORMATIONAL
        detail = f"no official source, so '{claim.modality}' was reduced to 'informational'"
    update["checks"] = [*claim.checks, Check(gate="authority", passed=False, detail=detail)]
    return claim.model_copy(update=update)


def apply_verdict(
    claim: Claim, verdict: Verdict | None, reason: str, sources: Mapping[str, Source]
) -> Claim:
    """Gate 5: fold in an independent reader's verdict. `None` means the reader could not run."""
    if claim.status is ClaimStatus.REJECTED:
        return claim
    kinds = {sources[c.source_id].kind for c in claim.citations if c.source_id in sources}
    if kinds == {SourceKind.PROBE}:
        return claim.model_copy(update={"status": ClaimStatus.OBSERVED})
    # Agreement on meaning cannot lift a claim above what its source is entitled to say.
    reported = claim.status if claim.status is ClaimStatus.REPORTED else None
    if verdict is None:
        check = Check(gate="independent_reading", passed=False, detail=reason or "not run")
        unread = reported or ClaimStatus.UNVERIFIED
        return claim.model_copy(update={"status": unread, "checks": [*claim.checks, check]})

    passed = verdict is Verdict.SUPPORTED
    checks = [
        *claim.checks,
        Check(gate="independent_reading", passed=passed, detail=f"{verdict}: {reason}"),
    ]
    if verdict in {Verdict.NOT_SUPPORTED, Verdict.CONTRADICTED}:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "confidence": Confidence.LOW,
                "checks": checks,
            }
        )
    # A partial match means the quote points this way without saying it outright: an inference.
    read = ClaimStatus.VERIFIED if passed else ClaimStatus.INFERRED
    return claim.model_copy(update={"status": reported or read, "checks": checks})


def narrow(
    claim: Claim, statement: str, quote: str, reason: str, texts: Mapping[str, str]
) -> Claim | None:
    """Replace an overstated claim with the checker's exact wording, if that wording holds up.

    The checker proposes what the source does say. It gets no free pass: the words it quotes for a
    dropped condition must be on the page, and every duration must appear in a quote. Returns None
    when it does not hold up, and the claim then stays an inference.
    """
    statement = statement.strip()
    if len(statement) < 10:
        return None
    citations = list(claim.citations)
    if quote.strip():
        source_id = citations[0].source_id
        found = locate(quote, texts.get(source_id, ""))
        if found.match is QuoteMatch.NOT_FOUND:
            return None
        if all(found.text not in c.quote for c in citations):
            citations.append(Citation(source_id=source_id, quote=found.text, match=found.match))
    candidate = check_numbers(
        claim.model_copy(update={"statement": statement, "citations": citations, "checks": []})
    )
    if candidate.status is ClaimStatus.REJECTED:
        return None
    status = ClaimStatus.REPORTED if claim.status is ClaimStatus.REPORTED else ClaimStatus.VERIFIED
    checks = [c for c in claim.checks if c.gate != "figures_in_quote"] + candidate.checks
    note = f"reworded to what the source says. First version: {claim.statement} ({reason})"
    checks.append(Check(gate="independent_reading", passed=True, detail=note))
    return candidate.model_copy(update={"status": status, "checks": checks})


def canonical_endpoint(value: str) -> str:
    parts = urlsplit(value.strip())
    return f"{parts.scheme.lower()}://{(parts.hostname or '').lower()}{parts.path.rstrip('/')}"


def detect_conflicts(claims: Iterable[Claim], sources: Mapping[str, Source]) -> list[Claim]:
    """Gate 6: two different answers to a single-answer question cannot both be verified.

    The better-sourced one stands. Equal authority leaves both disputed for a person to settle.
    """
    result = {c.id: c for c in claims}
    groups: dict[str, list[Claim]] = defaultdict(list)
    for claim in result.values():
        if claim.topic in SINGLE_VALUED_TOPICS and claim.value and claim.usable:
            groups[f"{claim.topic}|{(claim.applies_to or '').strip().lower()}"].append(claim)
    for group_key, members in groups.items():
        topic = group_key.split("|", 1)[0]
        by_value: dict[str, list[Claim]] = defaultdict(list)
        for claim in members:
            by_value[canonical_endpoint(claim.value or "")].append(claim)
        if len(by_value) < 2:
            continue
        rank = {
            value: min(
                (_best_tier(c, sources) or SourceTier.COMMUNITY, 0 if c.strong else 1)
                for c in group
            )
            for value, group in by_value.items()
        }
        best = min(rank.values())
        winners = [v for v, r in rank.items() if r == best]
        for value, group in by_value.items():
            if winners == [value]:
                continue
            others = ", ".join(v for v in by_value if v != value)
            for claim in group:
                check = Check(
                    gate="no_conflict", passed=False, detail=f"another {topic} was found: {others}"
                )
                result[claim.id] = claim.model_copy(
                    update={"status": ClaimStatus.DISPUTED, "checks": [*claim.checks, check]}
                )
    return list(result.values())


def score_confidence(claim: Claim, sources: Mapping[str, Source]) -> Claim:
    """Confidence is arithmetic over what was checked, so two readers get the same answer."""
    if claim.status in {ClaimStatus.REJECTED, ClaimStatus.DISPUTED, ClaimStatus.UNVERIFIED}:
        return claim.model_copy(update={"confidence": Confidence.LOW})
    if claim.status is ClaimStatus.OBSERVED:
        return claim.model_copy(update={"confidence": Confidence.HIGH})
    tier = _best_tier(claim, sources) or SourceTier.COMMUNITY
    clean = all(c.passed for c in claim.checks if c.gate == "figures_in_quote")
    if claim.status is ClaimStatus.VERIFIED and tier is SourceTier.OFFICIAL and clean:
        level = Confidence.HIGH
    elif claim.status in {ClaimStatus.VERIFIED, ClaimStatus.INFERRED}:
        level = Confidence.MEDIUM
    else:
        first_hand = any(
            sources[c.source_id].kind is SourceKind.FIRST_HAND
            for c in claim.citations
            if c.source_id in sources
        )
        level = Confidence.MEDIUM if first_hand else Confidence.LOW
    return claim.model_copy(update={"confidence": level})


def structural_gates(
    claim: Claim, sources: Mapping[str, Source], texts: Mapping[str, str]
) -> Claim:
    """Gates 1-4. Everything that can be decided without a model."""
    claim = anchor_citations(claim, sources, texts)
    claim = check_numbers(claim)
    return check_authority(claim, sources)


def finalize(claims: Iterable[Claim], sources: Mapping[str, Source]) -> list[Claim]:
    return [score_confidence(c, sources) for c in detect_conflicts(claims, sources)]
