"""Builds a `Guide` from a draft, enforcing that every reference and number is earned."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime

from .assessment import assess, build_timeline
from .catalog import STEP_PRICES
from .evidence import Claim, ClaimStatus, Source, SourceKind
from .guide import (
    CitedText,
    Guide,
    GuideDraft,
    GuidePath,
    MinuteRange,
    Observation,
    Origin,
    PathDraft,
    Provenance,
    ProviderProfile,
    Step,
    StepDraft,
    VerificationSummary,
    Wait,
    WaitBasis,
)
from .quotes import durations_in

_DAYS = {"minute": 1 / 1440, "hour": 1 / 24, "day": 1.0, "week": 7.0, "month": 30.0, "year": 365.0}


class GuideProblem(ValueError):
    """A draft that breaks the evidence rules. `problems` is written to be fed back to an agent."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def _claim_text(claims: Mapping[str, Claim], ids: Iterable[str]) -> str:
    parts: list[str] = []
    for claim_id in ids:
        claim = claims.get(claim_id)
        if claim:
            parts.append(claim.statement)
            parts.extend(c.quote for c in claim.citations)
    return " ".join(parts)


def _days_stated(text: str) -> set[float]:
    return {round(float(n) * _DAYS[unit], 3) for n, unit in durations_in(text)}


def _wait_problem(step: StepDraft, claims: Mapping[str, Claim]) -> str | None:
    wait = step.wait
    if wait is None:
        return None
    if wait.basis is WaitBasis.UNKNOWN:
        if wait.min_days is not None or wait.max_days is not None:
            return f"step {step.id}: an unknown wait must not carry numbers"
        return None
    if wait.min_days is None or wait.max_days is None or wait.min_days > wait.max_days:
        return f"step {step.id}: a {wait.basis} wait needs min_days <= max_days"
    stated = _days_stated(_claim_text(claims, wait.claim_ids))
    for value in (wait.min_days, wait.max_days):
        if value and not any(abs(value - s) <= max(0.02, s * 0.02) for s in stated):
            return (
                f"step {step.id}: the wait of {value:g} days is not stated by the claims it cites; "
                "cite the claim that states it or set basis to unknown"
            )
    return None


def _prose(draft: GuideDraft) -> Iterable[tuple[str, str, list[str] | None]]:
    """(where, text, claim ids that must back any duration). None means any usable claim will do."""
    yield "verdict", draft.verdict, None
    for path in draft.paths:
        yield f"path {path.key}", f"{path.choose_when} {path.outcome}", None
        for step in path.steps:
            text = f"{step.title} {step.detail} {step.done_when}"
            ids = [*step.claim_ids, *(step.wait.claim_ids if step.wait else [])]
            yield f"step {step.id}", text, ids
    for index, blocker in enumerate(draft.blockers):
        text = f"{blocker.title} {blocker.symptom} {blocker.fix}"
        yield f"blocker {index + 1}", text, blocker.claim_ids
    for cited in _oauth_texts(draft):
        yield "oauth reference", cited.text, cited.claim_ids


def _oauth_texts(draft: GuideDraft) -> Iterable[CitedText]:
    oauth = draft.oauth
    singles = (
        oauth.authorization_endpoint,
        oauth.token_endpoint,
        oauth.revocation_endpoint,
        oauth.pkce,
        oauth.client_authentication,
        oauth.access_token_lifetime,
        oauth.refresh_tokens,
    )
    yield from (s for s in singles if s is not None)
    yield from oauth.redirect_rules


def _referenced(draft: GuideDraft) -> Iterable[tuple[str, str]]:
    for path in draft.paths:
        for name in type(path.facts).model_fields:
            for claim_id in getattr(path.facts, name).claim_ids:
                yield f"path {path.key} fact {name}", claim_id
        for step in path.steps:
            ids = [*step.claim_ids, *(step.wait.claim_ids if step.wait else [])]
            for claim_id in ids:
                yield f"step {step.id}", claim_id
    for text in _oauth_texts(draft):
        for claim_id in text.claim_ids:
            yield "oauth reference", claim_id
    for scope in draft.scopes:
        for claim_id in scope.claim_ids:
            yield f"scope {scope.name}", claim_id
    for blocker in draft.blockers:
        for claim_id in blocker.claim_ids:
            yield f"blocker {blocker.title!r}", claim_id


def problems_in(draft: GuideDraft, claims: Mapping[str, Claim]) -> list[str]:
    problems: list[str] = []
    usable = {i for i, c in claims.items() if c.usable}
    for where, claim_id in _referenced(draft):
        if claim_id not in claims:
            problems.append(f"{where}: cites {claim_id}, which does not exist")
        elif claim_id not in usable:
            problems.append(f"{where}: cites {claim_id}, which failed verification")

    keys = [p.key for p in draft.paths]
    if not draft.paths:
        problems.append("a guide needs at least one path")
    if len(set(keys)) != len(keys):
        problems.append("path keys must be unique")
    if draft.default_path not in keys:
        problems.append(f"default_path {draft.default_path!r} is not one of {keys}")
    for path in draft.paths:
        ids = [s.id for s in path.steps]
        if len(set(ids)) != len(ids):
            problems.append(f"path {path.key}: step ids must be unique")
        if not path.steps:
            problems.append(f"path {path.key}: has no steps")
        problems += [p for p in (_wait_problem(s, claims) for s in path.steps) if p]

    all_text = _claim_text(claims, usable)
    for where, text, cited in _prose(draft):
        backing = all_text if cited is None else _claim_text(claims, cited)
        invented = durations_in(text) - durations_in(backing)
        if invented:
            spans = ", ".join(sorted(f"{n} {u}(s)" for n, u in invented))
            problems.append(f"{where}: states {spans}, which its claims do not support; remove it")
    return problems


def _step(draft: StepDraft) -> Step:
    price = STEP_PRICES[draft.kind]
    return Step(
        **draft.model_dump(),
        actor=price.actor,
        actor_reason=price.reason,
        effort=MinuteRange(low=price.low, high=price.high),
        recurring=price.recurring,
    )


def _path(draft: PathDraft, claims: Mapping[str, Claim]) -> GuidePath:
    steps = [_step(s) for s in draft.steps]
    return GuidePath(
        key=draft.key,
        name=draft.name,
        choose_when=draft.choose_when,
        outcome=draft.outcome,
        facts=draft.facts,
        steps=steps,
        assessment=assess(draft.facts, claims),
        timeline=build_timeline(steps),
    )


def summarize(claims: Iterable[Claim]) -> VerificationSummary:
    counts = Counter(str(c.status) for c in claims)
    return VerificationSummary(**{str(s): counts.get(str(s), 0) for s in ClaimStatus})


def assemble(
    *,
    provider: ProviderProfile,
    draft: GuideDraft,
    claims: list[Claim],
    sources: list[Source],
    observations: list[Observation],
    origin: Origin,
    generated_at: datetime,
    run_id: str | None = None,
    model: str | None = None,
    missing: list[str] | None = None,
    notes: list[str] | None = None,
) -> Guide:
    by_id = {c.id: c for c in claims}
    problems = problems_in(draft, by_id)
    if problems:
        raise GuideProblem(problems)
    cited = {c.source_id for claim in claims for c in claim.citations}
    return Guide(
        provider=provider,
        verdict=draft.verdict,
        default_path=draft.default_path,
        paths=[_path(p, by_id) for p in draft.paths],
        oauth=draft.oauth,
        scopes=draft.scopes,
        blockers=draft.blockers,
        open_questions=draft.open_questions,
        observations=observations,
        claims=claims,
        sources=[s for s in sources if s.id in cited or s.kind is SourceKind.PROBE],
        provenance=Provenance(
            origin=origin,
            generated_at=generated_at,
            run_id=run_id,
            model=model,
            complete=not missing,
            missing=missing or [],
            summary=summarize(claims),
            notes=notes or [],
        ),
    )


def prune(draft: GuideDraft, claims: Mapping[str, Claim]) -> GuideDraft:
    """Last resort for a generated draft: drop what cannot be backed instead of publishing it.

    Used only after the synthesis agent has been shown its problems and still left some.
    """
    usable = {i for i, c in claims.items() if c.usable}

    def keep(ids: list[str]) -> list[str]:
        return [i for i in ids if i in usable]

    draft = draft.model_copy(deep=True)
    all_text = _claim_text(claims, usable)
    if durations_in(draft.verdict) - durations_in(all_text):
        draft.verdict = "See the paths below for what each route involves."
    paths: list[PathDraft] = []
    seen: set[str] = set()
    for path in draft.paths:
        if path.key in seen or not path.steps:
            continue
        seen.add(path.key)
        for name in type(path.facts).model_fields:
            fact = getattr(path.facts, name)
            fact.claim_ids = keep(fact.claim_ids)
        for attr in ("choose_when", "outcome"):
            if durations_in(getattr(path, attr)) - durations_in(all_text):
                setattr(path, attr, "Timing for this path is not published; see its steps.")
        for number, step in enumerate(path.steps, start=1):
            step.id = f"{path.key}-{number}"
            step.claim_ids = keep(step.claim_ids)
            if step.wait:
                step.wait.claim_ids = keep(step.wait.claim_ids)
                if _wait_problem(step, claims):
                    step.wait = Wait(label=step.wait.label)
            ids = [*step.claim_ids, *(step.wait.claim_ids if step.wait else [])]
            backed = durations_in(_claim_text(claims, ids))
            for attr in ("title", "detail", "done_when"):
                if durations_in(getattr(step, attr)) - backed:
                    setattr(step, attr, _without_durations(getattr(step, attr), backed))
        paths.append(path)
    draft.paths = paths
    if paths and draft.default_path not in seen:
        draft.default_path = paths[0].key
    for scope in draft.scopes:
        scope.claim_ids = keep(scope.claim_ids)
    blockers = []
    for blocker in draft.blockers:
        blocker.claim_ids = keep(blocker.claim_ids)
        text = f"{blocker.title} {blocker.symptom} {blocker.fix}"
        if not durations_in(text) - durations_in(_claim_text(claims, blocker.claim_ids)):
            blockers.append(blocker)
    draft.blockers = blockers

    def clean(text: CitedText | None) -> CitedText | None:
        if text is None:
            return None
        text.claim_ids = keep(text.claim_ids)
        backed = durations_in(_claim_text(claims, text.claim_ids))
        return text if text.claim_ids and not durations_in(text.text) - backed else None

    oauth = draft.oauth
    for name in type(oauth).model_fields:
        if name == "redirect_rules":
            oauth.redirect_rules = [t for t in map(clean, oauth.redirect_rules) if t]
        else:
            setattr(oauth, name, clean(getattr(oauth, name)))
    return draft


def _without_durations(text: str, backed: set[tuple[str, str]]) -> str:
    sentences = [s for s in text.replace("\n", " ").split(". ") if not durations_in(s) - backed]
    return ". ".join(sentences).strip() or "See the cited source."
