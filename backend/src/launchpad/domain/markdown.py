"""A guide as Markdown, to read, commit to a repository or hand to a coding agent."""

from __future__ import annotations

from .guide import Actor, Guide, GuidePath, Step, Timeline, WaitBasis

_ACTORS = {Actor.AGENT: "agent", Actor.TOGETHER: "you + agent", Actor.YOU: "you"}


def minutes(value: int) -> str:
    if value < 90:
        return f"{value} min"
    hours = value / 60
    if hours < 16:
        return f"{hours:.1f}".removesuffix(".0") + " h"
    return f"{hours / 6:.0f} working days"


def days(value: float) -> str:
    if value < 1:
        return minutes(max(1, round(value * 1440)))
    if value < 21:
        return f"{value:.0f} day" + ("" if round(value) == 1 else "s")
    if value < 90:
        return f"{value / 7:.0f} weeks"
    return f"{value / 30:.0f} months"


def _span(low: str, high: str) -> str:
    return low if low == high else f"{low} to {high}"


def _days_span(low: float, high: float) -> str:
    """ "Up to 10 days" has no lower end, and inventing one would be a claim of its own."""
    return f"up to {days(high)}" if low == 0 else _span(days(low), days(high))


def waiting(timeline: Timeline) -> str:
    if timeline.basis == "none":
        return "none"
    known = _days_span(timeline.wait_min_days, timeline.wait_max_days)
    if timeline.basis == "unknown":
        return "unknown (the provider publishes no time)"
    source = "reported by developers" if timeline.basis == "first_hand" else "documented"
    if timeline.basis == "mixed":
        source = "part documented, part reported"
    more = ", plus a wait with no published time" if timeline.open_ended else ""
    return f"{known} ({source}{more})"


def _refs(ids: list[str]) -> str:
    return f" [{', '.join(ids)}]" if ids else ""


def _step(number: int, step: Step) -> list[str]:
    effort = _span(minutes(step.effort.low), minutes(step.effort.high))
    lines = [
        f"{number}. **{step.title}** ({_ACTORS[step.actor]}, {effort}){_refs(step.claim_ids)}",
        *(f"   {line}".rstrip() for line in step.detail.splitlines()),
        f"   Done when: {step.done_when}",
    ]
    if step.url:
        lines.append(f"   Link: {step.url}")
    if step.wait:
        wait = step.wait
        if wait.basis is WaitBasis.UNKNOWN or wait.min_days is None or wait.max_days is None:
            span = "no published time"
        else:
            span = _days_span(wait.min_days, wait.max_days)
        label = wait.label.rstrip(" .;,")
        lines.append(f"   Wait: {label}, {span}{_refs(wait.claim_ids)}")
    if step.agent_prompt:
        lines += ["", "   ```text", *(f"   {x}" for x in step.agent_prompt.splitlines()), "   ```"]
    return [*lines, ""]


def _path(path: GuidePath, *, default: bool) -> list[str]:
    score = path.assessment
    span = _span(str(score.score_low), str(score.score_high))
    band = _span(score.band_low.replace("_", " "), score.band_high.replace("_", " "))
    work = path.timeline.hands_on
    lines = [
        f"## Path: {path.name}" + (" (most integrations)" if default else ""),
        "",
        f"Choose this when: {path.choose_when}",
        "",
        f"- Difficulty: {band}, {span} of 100, {score.confidence} confidence",
        f"- Hands-on: {_span(minutes(work.low), minutes(work.high))} (our estimate)",
        f"- Waiting: {waiting(path.timeline)}",
        f"- Outcome: {path.outcome}",
        "",
    ]
    for number, step in enumerate(path.steps, start=1):
        lines += _step(number, step)
    return lines


def to_markdown(guide: Guide, *, url: str | None = None) -> str:
    provider = guide.provider
    made = guide.provenance
    lines = [
        f"# {provider.name}: OAuth setup and approval",
        "",
        guide.verdict,
        "",
        f"Researched {made.generated_at:%Y-%m-%d}"
        + (f". Latest version: {url}" if url else "")
        + ". Bracketed ids point to the evidence at the end.",
        "",
    ]
    if made.missing:
        lines += [f"> Incomplete: {', '.join(made.missing)} did not finish.", ""]
    for path in sorted(guide.paths, key=lambda p: p.key != guide.default_path):
        lines += _path(path, default=path.key == guide.default_path)

    reference = [
        ("Authorization endpoint", guide.oauth.authorization_endpoint),
        ("Token endpoint", guide.oauth.token_endpoint),
        ("Revocation endpoint", guide.oauth.revocation_endpoint),
        ("PKCE", guide.oauth.pkce),
        ("Client authentication", guide.oauth.client_authentication),
        ("Access token lifetime", guide.oauth.access_token_lifetime),
        ("Refresh tokens", guide.oauth.refresh_tokens),
        *(("Redirect rule", rule) for rule in guide.oauth.redirect_rules),
    ]
    lines += ["## OAuth reference", ""]
    lines += [f"- {name}: {item.text}{_refs(item.claim_ids)}" for name, item in reference if item]
    if guide.scopes:
        lines += ["", "## Scopes", ""]
        lines += [
            f"- `{s.name}` ({s.sensitivity}): {s.purpose}{_refs(s.claim_ids)}" for s in guide.scopes
        ]
    if guide.blockers:
        lines += ["", "## If you get stuck", ""]
        for blocker in guide.blockers:
            lines.append(f"- **{blocker.title}**{_refs(blocker.claim_ids)}")
            lines.append(f"  You see: {blocker.symptom}")
            lines.append(f"  Do this: {blocker.fix}")
    if guide.open_questions:
        lines += ["", "## Not established", ""]
        lines += [
            f"- {q.question} {q.why_it_matters} To settle it: {q.how_to_resolve}"
            for q in guide.open_questions
        ]
    if guide.observations:
        lines += ["", "## What we tried", ""]
        lines += [f"- {o.request}: {o.result}. {o.meaning}" for o in guide.observations]
    sources = {s.id: s for s in guide.sources}
    lines += ["", "## Evidence", ""]
    for claim in guide.claims:
        if not claim.usable:
            continue
        lines.append(f"- [{claim.id}] {claim.statement} ({claim.status}, {claim.confidence})")
        for citation in claim.citations:
            source = sources.get(citation.source_id)
            if source:
                lines.append(f'  "{citation.quote}" ({source.title}, {source.url})')
    return "\n".join(lines).rstrip() + "\n"
