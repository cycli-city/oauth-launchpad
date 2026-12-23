"""Turns cited facts into a difficulty score and a timeline. No model is involved.

Unknown facts never lower or raise the score. They widen the range, so a thinly documented provider
reads as "20 to 55, low confidence" rather than as a confident guess.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from .evidence import Claim, ClaimStatus
from .guide import (
    AccountAccess,
    Assessment,
    Band,
    Dimension,
    MinuteRange,
    PathFacts,
    PreApprovalAccess,
    Registration,
    Review,
    ScopeBurden,
    SecurityAssessment,
    Step,
    StepKind,
    Timeline,
    Upkeep,
    WaitBasis,
)

MAX_LEVEL = 4
FOCUSED_MINUTES_PER_DAY = 6 * 60


@dataclass(frozen=True)
class DimensionRule:
    key: str
    label: str
    weight: int
    levels: Mapping[StrEnum, tuple[int, str]]


RULES: tuple[DimensionRule, ...] = (
    DimensionRule(
        "account_access",
        "Developer account",
        10,
        {
            AccountAccess.SELF_SERVE: (0, "Anyone can sign up and start."),
            AccountAccess.PAID_OR_ORG: (2, "Needs a paid plan or an organisation account."),
            AccountAccess.GATED: (4, "The provider has to let you in first."),
        },
    ),
    DimensionRule(
        "registration",
        "App registration",
        8,
        {
            Registration.INSTANT: (0, "One form, and credentials straight away."),
            Registration.MULTI_STEP: (2, "Several screens or products to configure."),
            Registration.MANUAL_REQUEST: (4, "Credentials are issued on request."),
        },
    ),
    DimensionRule(
        "scope_burden",
        "Scope sensitivity",
        12,
        {
            ScopeBurden.STANDARD: (0, "Scopes on this path carry no extra conditions."),
            ScopeBurden.ELEVATED: (2, "Scopes on this path are treated as sensitive."),
            ScopeBurden.RESTRICTED: (4, "Scopes on this path are the most tightly controlled."),
        },
    ),
    DimensionRule(
        "review",
        "Provider review",
        25,
        {
            Review.NONE: (0, "No review stands between you and real users."),
            Review.LIGHTWEIGHT: (2, "A short check of the app's details."),
            Review.FULL: (4, "A person reviews the app and how it uses data."),
        },
    ),
    DimensionRule(
        "security_assessment",
        "Security assessment",
        15,
        {
            SecurityAssessment.NONE: (0, "No outside assessment."),
            SecurityAssessment.POSSIBLE: (2, "May be required, depending on how you use the data."),
            SecurityAssessment.REQUIRED: (4, "An outside assessment is required."),
        },
    ),
    DimensionRule(
        "pre_approval_access",
        "Use before approval",
        10,
        {
            PreApprovalAccess.UNRESTRICTED: (0, "Real users can connect from day one."),
            PreApprovalAccess.CAPPED_USERS: (2, "A limited number of users until approved."),
            PreApprovalAccess.OWN_ACCOUNTS: (3, "Only accounts you control until approved."),
            PreApprovalAccess.NOTHING: (4, "Nothing works until you are approved."),
        },
    ),
    DimensionRule(
        "upkeep",
        "Upkeep",
        5,
        {
            Upkeep.NONE: (0, "Nothing recurring found."),
            Upkeep.TOKEN_ROTATION: (1, "Tokens have to be refreshed or rotated."),
            Upkeep.PERIODIC_CHECKUP: (3, "The provider asks you to recertify."),
            Upkeep.ANNUAL_AUDIT: (4, "The assessment repeats every year."),
        },
    ),
)
ARTIFACT_WEIGHT = 15
TOTAL_WEIGHT = sum(r.weight for r in RULES) + ARTIFACT_WEIGHT

_BANDS = (
    (20, Band.STRAIGHTFORWARD),
    (45, Band.MODERATE),
    (70, Band.DEMANDING),
    (101, Band.VERY_DEMANDING),
)
# A fact needs one of these behind it to count as known.
_COUNTS = frozenset(
    {ClaimStatus.VERIFIED, ClaimStatus.OBSERVED, ClaimStatus.INFERRED, ClaimStatus.REPORTED}
)


def band_for(score: float) -> Band:
    return next(band for limit, band in _BANDS if score < limit)


def _artifact_level(count: int) -> int:
    return min(MAX_LEVEL, (count + 1) // 2)


def assess(facts: PathFacts, claims: Mapping[str, Claim]) -> Assessment:
    dimensions: list[Dimension] = []
    weak: list[Dimension] = []

    def backing(ids: Iterable[str]) -> list[str]:
        return [i for i in ids if i in claims and claims[i].status in _COUNTS]

    for rule in RULES:
        fact: Any = getattr(facts, rule.key)
        cited = backing(fact.claim_ids)
        if fact.value is None or not cited:
            reason = (
                "Not established by any source we found."
                if fact.value is None
                else "Suggested, but no surviving evidence backs it."
            )
            dimensions.append(_unknown(rule.key, rule.label, rule.weight, reason))
            continue
        level, reason = rule.levels[fact.value]
        dimension = Dimension(
            key=rule.key,
            label=rule.label,
            weight=rule.weight,
            level=level,
            value=str(fact.value),
            points=rule.weight * level / MAX_LEVEL,
            reason=f"{reason} Implied by the sources, not stated." if fact.implied else reason,
            implied=fact.implied,
            claim_ids=cited,
        )
        dimensions.append(dimension)
        if fact.implied or not any(claims[i].strong for i in cited):
            weak.append(dimension)

    artifacts = facts.review_artifacts
    cited = backing(artifacts.claim_ids)
    if facts.review.value is Review.NONE and backing(facts.review.claim_ids):
        # No review means nothing to prepare for one; the review claim already proves it.
        dimensions.append(_artifacts(0, "Nothing to submit.", backing(facts.review.claim_ids)))
    elif artifacts.known and cited:
        count = len(set(artifacts.items))
        noun = "item" if count == 1 else "items"
        dimensions.append(_artifacts(count, f"{count} {noun} to prepare for the reviewer.", cited))
        if not any(claims[i].strong for i in cited):
            weak.append(dimensions[-1])
    else:
        dimensions.append(
            _unknown(
                "review_artifacts",
                "Review paperwork",
                ARTIFACT_WEIGHT,
                "We could not establish what a reviewer asks for.",
            )
        )

    known = [d for d in dimensions if d.level is not None]
    unknown = [d for d in dimensions if d.level is None]
    low = sum(d.points for d in known)
    high = low + sum(d.weight for d in unknown)
    score_low, score_high = round(100 * low / TOTAL_WEIGHT), round(100 * high / TOTAL_WEIGHT)
    confidence, why = _confidence(weak, unknown)
    return Assessment(
        score_low=score_low,
        score_high=score_high,
        band_low=band_for(score_low),
        band_high=band_for(score_high),
        confidence=confidence,
        confidence_reason=why,
        dimensions=dimensions,
    )


def _unknown(key: str, label: str, weight: int, reason: str) -> Dimension:
    return Dimension(
        key=key, label=label, weight=weight, level=None, value=None, points=0, reason=reason
    )


def _artifacts(count: int, reason: str, claim_ids: list[str]) -> Dimension:
    level = _artifact_level(count)
    return Dimension(
        key="review_artifacts",
        label="Review paperwork",
        weight=ARTIFACT_WEIGHT,
        level=level,
        value=str(count),
        points=ARTIFACT_WEIGHT * level / MAX_LEVEL,
        reason=reason,
        claim_ids=claim_ids,
    )


def _confidence(
    weak: list[Dimension], unknown: list[Dimension]
) -> tuple[Literal["high", "medium", "low"], str]:
    """Judged by points at stake, so one unknown minor factor does not sink a solid score."""

    def names(items: list[Dimension]) -> str:
        return ", ".join(d.label.lower() for d in items)

    at_stake = sum(d.weight for d in unknown)
    soft = sum(d.weight for d in weak)
    parts = []
    if unknown:
        parts.append(f"Not established: {names(unknown)}.")
    if weak:
        parts.append(f"Implied or reported rather than stated: {names(weak)}.")
    if not parts:
        return "high", "Every factor is stated by the provider or was observed directly."
    level: Literal["high", "medium", "low"]
    if at_stake > 20:
        level = "low"
    elif at_stake == 0 and soft <= 15:
        level = "high"
    else:
        level = "medium"
    return level, " ".join(parts)


def build_timeline(steps: Iterable[Step]) -> Timeline:
    steps = [s for s in steps if not s.recurring]
    low = sum(s.effort.low for s in steps)
    high = sum(s.effort.high for s in steps)
    waits = [(s, s.wait) for s in steps if s.wait is not None]
    wait_low = sum(w.min_days or 0 for _, w in waits)
    wait_high = sum(w.max_days or 0 for _, w in waits)
    unknown = [w.label for _, w in waits if w.basis is WaitBasis.UNKNOWN]
    # What the known part rests on. `open_ended` already says that some of it is unknown.
    bases = {w.basis for _, w in waits} - {WaitBasis.UNKNOWN}
    basis: Literal["none", "documented", "first_hand", "mixed", "unknown"]
    if not waits:
        basis = "none"
    elif not bases:
        basis = "unknown"
    elif bases == {WaitBasis.DOCUMENTED}:
        basis = "documented"
    elif bases == {WaitBasis.FIRST_HAND}:
        basis = "first_hand"
    else:
        basis = "mixed"
    elapsed_low = low / FOCUSED_MINUTES_PER_DAY + wait_low
    elapsed_high = high / FOCUSED_MINUTES_PER_DAY + wait_high
    review_wait = [
        w.max_days for s, w in waits if s.kind is StepKind.SUBMIT_REVIEW and w.max_days is not None
    ]
    return Timeline(
        hands_on=MinuteRange(low=low, high=high),
        wait_min_days=round(wait_low, 2),
        wait_max_days=round(wait_high, 2),
        open_ended=bool(unknown),
        unknown_waits=unknown,
        elapsed_min_days=round(elapsed_low, 2),
        elapsed_max_days=round(elapsed_high, 2),
        resubmit_elapsed_max_days=(
            round(elapsed_high + max(review_wait), 2) if review_wait else None
        ),
        basis=basis,
    )
