"""Writes the guide from surviving claims, then has code check and price it.

The model fills in `Draft`, which has no field for a score, a duration of work or a status. Drafts
that cite missing claims or state unsupported durations go back with the list of problems.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel

from ..domain.assemble import GuideProblem, assemble, problems_in, prune
from ..domain.evidence import Claim, ClaimStatus
from ..domain.guide import (
    AccountAccess,
    Artifacts,
    Blocker,
    CitedText,
    Fact,
    Guide,
    GuideDraft,
    OAuthReference,
    OpenQuestion,
    Origin,
    PathDraft,
    PathFacts,
    PreApprovalAccess,
    Registration,
    Review,
    ReviewArtifact,
    ScopeBurden,
    ScopeInfo,
    ScopeSensitivity,
    SecurityAssessment,
    StepDraft,
    StepKind,
    Upkeep,
    Wait,
    WaitBasis,
)
from ..llm.gateway import ModelGateway, Usage
from . import prompts
from .workspace import Workspace

MAX_REVISIONS = 2

# The model-facing schema avoids optional and union fields, which structured outputs limit: absence
# is an explicit "unknown", "none" or empty string and is converted below.


class FactKey(StrEnum):
    ACCOUNT_ACCESS = "account_access"
    REGISTRATION = "registration"
    SCOPE_BURDEN = "scope_burden"
    REVIEW = "review"
    SECURITY_ASSESSMENT = "security_assessment"
    PRE_APPROVAL_ACCESS = "pre_approval_access"
    UPKEEP = "upkeep"


_FACT_TYPES: dict[FactKey, type[StrEnum]] = {
    FactKey.ACCOUNT_ACCESS: AccountAccess,
    FactKey.REGISTRATION: Registration,
    FactKey.SCOPE_BURDEN: ScopeBurden,
    FactKey.REVIEW: Review,
    FactKey.SECURITY_ASSESSMENT: SecurityAssessment,
    FactKey.PRE_APPROVAL_ACCESS: PreApprovalAccess,
    FactKey.UPKEEP: Upkeep,
}


class DraftFact(BaseModel):
    key: FactKey
    value: str
    implied: bool
    claim_ids: list[str]


class DraftArtifacts(BaseModel):
    known: bool
    items: list[ReviewArtifact]
    claim_ids: list[str]


class DraftWait(BaseModel):
    basis: Literal["none", "documented", "first_hand", "unknown"]
    label: str
    min_days: float
    max_days: float
    claim_ids: list[str]


class DraftStep(BaseModel):
    kind: StepKind
    title: str
    detail: str
    done_when: str
    claim_ids: list[str]
    url: str
    agent_prompt: str
    wait: DraftWait


class DraftPath(BaseModel):
    key: str
    name: str
    choose_when: str
    outcome: str
    facts: list[DraftFact]
    review_artifacts: DraftArtifacts
    steps: list[DraftStep]


class OAuthField(StrEnum):
    AUTHORIZATION_ENDPOINT = "authorization_endpoint"
    TOKEN_ENDPOINT = "token_endpoint"  # noqa: S105
    REVOCATION_ENDPOINT = "revocation_endpoint"
    PKCE = "pkce"
    CLIENT_AUTHENTICATION = "client_authentication"
    REDIRECT_RULE = "redirect_rule"
    ACCESS_TOKEN_LIFETIME = "access_token_lifetime"  # noqa: S105
    REFRESH_TOKENS = "refresh_tokens"


class DraftOAuth(BaseModel):
    field: OAuthField
    text: str
    claim_ids: list[str]


class DraftScope(BaseModel):
    name: str
    purpose: str
    sensitivity: ScopeSensitivity
    claim_ids: list[str]


class DraftBlocker(BaseModel):
    title: str
    symptom: str
    fix: str
    claim_ids: list[str]
    path_keys: list[str]


class DraftQuestion(BaseModel):
    question: str
    why_it_matters: str
    how_to_resolve: str


class Draft(BaseModel):
    verdict: str
    default_path: str
    paths: list[DraftPath]
    oauth: list[DraftOAuth]
    scopes: list[DraftScope]
    blockers: list[DraftBlocker]
    open_questions: list[DraftQuestion]


_FACT_HELP = {
    FactKey.ACCOUNT_ACCESS: "self_serve | paid_or_org | gated (provider must admit you) | unknown",
    FactKey.REGISTRATION: "instant (one form, credentials at once) | multi_step | manual_request "
    "| unknown",
    FactKey.SCOPE_BURDEN: "standard | elevated (provider calls them sensitive) | restricted (most "
    "tightly controlled) | unknown",
    FactKey.REVIEW: "none | lightweight (short or automated check) | full (a person reviews the "
    "app) | unknown. This is the review needed for this path, not for a marketplace listing",
    FactKey.SECURITY_ASSESSMENT: "none | possible | required | unknown",
    FactKey.PRE_APPROVAL_ACCESS: "unrestricted | capped_users | own_accounts | nothing | unknown",
    FactKey.UPKEEP: "none | token_rotation | periodic_checkup | annual_audit | unknown",
}


def _claim_view(claim: Claim) -> dict[str, Any]:
    view: dict[str, Any] = {
        "id": claim.id,
        "topic": claim.topic,
        "statement": claim.statement,
        "modality": claim.modality,
        "status": claim.status,
        "quote": claim.citations[0].quote if claim.citations else "",
    }
    if claim.value:
        view["value"] = claim.value
    if claim.applies_to:
        view["applies_to"] = claim.applies_to
    if claim.status is ClaimStatus.INFERRED and claim.checks:
        view["caveat"] = claim.checks[-1].detail
    return view


def build_prompt(ws: Workspace, missing: list[str]) -> str:
    assert ws.profile is not None
    claims = [_claim_view(c) for c in ws.claims.values() if c.usable]
    facts = "\n".join(f"- {key}: {text}" for key, text in _FACT_HELP.items())
    kinds = ", ".join(StepKind)
    gaps = [f"- {g.question} (looked: {g.tried})" for g in ws.gaps]
    gaps += [f"- {q} (no claim covers it)" for q in missing]
    observations = "\n".join(
        f"- {o.name}: {o.request} -> {o.result}. {o.meaning}" for o in ws.observations
    )
    return f"""\
Provider: {ws.profile.name} ({ws.profile.domain}). {ws.profile.summary}
App console: {ws.profile.portal_url or "not established"}

Claims (JSON). Where a step rests on a `reported` claim, say who reports it. Do not write words \
like "inferred" or "verified" in the guide; the reader sees each claim's status next to the text.
{json.dumps(claims, indent=1, ensure_ascii=False)}

What we tried ourselves:
{observations or "- nothing"}

Not established:
{chr(10).join(gaps) or "- nothing noted"}

Fact values, give all seven for every path:
{facts}

Step kinds: {kinds}
Use empty strings and empty lists where something does not apply, and wait basis "none" with zeros \
for steps with no waiting."""


def to_guide_draft(draft: Draft) -> GuideDraft:
    paths: list[PathDraft] = []
    for path in draft.paths:
        facts: dict[str, Any] = {}
        for fact in path.facts:
            kind = _FACT_TYPES[fact.key]
            known = fact.value in {str(v) for v in kind}
            facts[fact.key] = Fact[kind](  # type: ignore[valid-type]
                value=kind(fact.value) if known else None,
                claim_ids=fact.claim_ids,
                implied=fact.implied,
            ).model_dump()
        steps = [_step(path.key, i, s) for i, s in enumerate(path.steps, start=1)]
        paths.append(
            PathDraft(
                key=path.key,
                name=path.name,
                choose_when=path.choose_when,
                outcome=path.outcome,
                facts=PathFacts.model_validate(
                    {**facts, "review_artifacts": Artifacts(**path.review_artifacts.model_dump())}
                ),
                steps=steps,
            )
        )
    oauth: dict[str, Any] = {"redirect_rules": []}
    for item in draft.oauth:
        cited = CitedText(text=item.text, claim_ids=item.claim_ids)
        if item.field is OAuthField.REDIRECT_RULE:
            oauth["redirect_rules"].append(cited)
        else:
            oauth.setdefault(str(item.field), cited)
    return GuideDraft(
        verdict=draft.verdict,
        default_path=draft.default_path,
        paths=paths,
        oauth=OAuthReference(**oauth),
        scopes=[ScopeInfo(**s.model_dump()) for s in draft.scopes],
        blockers=[Blocker(**b.model_dump()) for b in draft.blockers],
        open_questions=[OpenQuestion(**q.model_dump()) for q in draft.open_questions],
    )


def _step(path_key: str, number: int, step: DraftStep) -> StepDraft:
    wait = None
    if step.wait.basis != "none":
        basis = WaitBasis(step.wait.basis)
        known = basis is not WaitBasis.UNKNOWN
        wait = Wait(
            label=step.wait.label or step.title,
            basis=basis,
            min_days=step.wait.min_days if known else None,
            max_days=step.wait.max_days if known else None,
            claim_ids=step.wait.claim_ids,
        )
    return StepDraft(
        id=f"{path_key}-{number}",
        kind=step.kind,
        title=step.title,
        detail=step.detail,
        done_when=step.done_when,
        claim_ids=step.claim_ids,
        url=step.url if step.url.startswith("https://") else None,
        agent_prompt=step.agent_prompt or None,
        wait=wait,
    )


async def synthesize(
    ws: Workspace,
    gateway: ModelGateway,
    *,
    run_id: str,
    missing_topics: list[str],
    editor_brief: str = "",
    failed_nodes: list[str],
) -> tuple[Guide, Usage]:
    assert ws.profile is not None
    usage = Usage()
    prompt = build_prompt(ws, missing_topics)
    if editor_brief:
        prompt += f"\n\nFrom the editor, on what this guide should cover:\n{editor_brief}"
    asked = prompt
    guide_draft: GuideDraft | None = None
    problems: list[str] = []
    for attempt in range(MAX_REVISIONS + 1):
        draft, used = await gateway.generate(
            name="synthesize", system=prompts.SYNTHESIZE, prompt=asked, schema=Draft
        )
        usage.add(used)
        guide_draft = to_guide_draft(draft)
        problems = problems_in(guide_draft, ws.claims)
        if not problems:
            break
        await ws.emit("guide.revised", {"attempt": attempt + 1, "problems": problems[:8]})
        listed = "\n".join(f"- {p}" for p in problems[:30])
        asked = (
            f"{prompt}\n\nYour previous draft:\n{draft.model_dump_json()}\n\n"
            f"It breaks these rules. Return the whole guide again with them fixed:\n{listed}"
        )
    assert guide_draft is not None
    notes: list[str] = []
    if problems:
        guide_draft = prune(guide_draft, ws.claims)
        notes.append(f"{len(problems)} unsupported statements were removed from the draft.")
    try:
        guide = assemble(
            provider=ws.profile,
            draft=guide_draft,
            claims=list(ws.claims.values()),
            sources=list(ws.sources.values()),
            observations=ws.observations,
            origin=Origin.GENERATED,
            generated_at=datetime.now(UTC),
            run_id=run_id,
            model=gateway.label,
            missing=failed_nodes,
            notes=notes,
        )
    except GuideProblem as exc:
        await ws.emit("guide.refused", {"problems": exc.problems[:8]})
        raise
    return guide, usage
