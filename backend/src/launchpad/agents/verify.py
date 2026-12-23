"""An independent reader for every claim that passed the structural gates."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

import structlog
from pydantic import BaseModel

from ..domain.assemble import summarize
from ..domain.evidence import Claim, ClaimStatus, Source, SourceKind, Topic
from ..domain.quotes import normalize
from ..domain.verification import Verdict, apply_verdict, finalize, narrow
from ..llm.gateway import ModelError, ModelGateway, Usage
from . import prompts
from .workspace import Workspace

log = structlog.get_logger(__name__)

BATCH = 10
PARALLEL = 4
CONTEXT_CHARS = 700

READING = "independent_reading"
_UNREAD = "the independent check could not run"

# What a developer needs answered before they can plan. Unanswered ones become open questions.
KEY_TOPICS: dict[Topic, str] = {
    Topic.REGISTRATION: "Where and how is the app registered?",
    Topic.REDIRECT_URI: "What are the redirect URI rules?",
    Topic.AUTHORIZATION_ENDPOINT: "What is the authorization endpoint?",
    Topic.TOKEN_ENDPOINT: "What is the token endpoint?",
    Topic.SCOPES: "Which scopes are needed?",
    Topic.REFRESH_TOKEN: "Do tokens expire, and how are they renewed?",
    Topic.TESTING_MODE: "What can an unapproved app do?",
    Topic.REVIEW_REQUIREMENT: "Is review needed before other people can connect?",
}


class ClaimVerdict(BaseModel):
    claim_id: str
    verdict: Verdict
    reason: str
    # For `partial` only: the statement the text does support, and the words that carry whatever
    # the original left out. Empty otherwise.
    exact_statement: str
    exact_quote: str


class Verdicts(BaseModel):
    verdicts: list[ClaimVerdict]


def surrounding(quote: str, text: str) -> str:
    """The quote with some of the page around it, so a dropped condition can be seen."""
    at = text.find(quote)
    if at < 0:
        # Stored quotes have collapsed whitespace, so look for the opening words instead.
        opening = " ".join(quote.split()[:4])
        at = max(text.find(opening), 0)
    start = max(0, at - CONTEXT_CHARS)
    return text[start : at + len(quote) + CONTEXT_CHARS]


def render_for_review(claim: Claim, sources: dict[str, Source], texts: dict[str, str]) -> str:
    parts = [f'<claim id="{claim.id}" modality="{claim.modality}">', claim.statement]
    if claim.applies_to:
        parts.append(f"Applies to: {claim.applies_to}")
    for citation in claim.citations:
        source = sources[citation.source_id]
        context = surrounding(citation.quote, texts.get(citation.source_id, ""))
        parts.append(f'<source title="{source.title}" url="{source.url}">')
        parts.append(f"<quote>{citation.quote}</quote>")
        if normalize(context) != normalize(citation.quote):
            parts.append(f"<around_the_quote>{context}</around_the_quote>")
        parts.append("</source>")
    return "\n".join([*parts, "</claim>"])


async def judge(
    claims: list[Claim],
    sources: dict[str, Source],
    texts: dict[str, str],
    gateway: ModelGateway,
) -> tuple[dict[str, ClaimVerdict], dict[str, str], Usage]:
    """Verdicts by claim id, plus a reason for each claim that could not be read."""
    usage = Usage()
    verdicts: dict[str, ClaimVerdict] = {}
    failures: dict[str, str] = {}
    slots = asyncio.Semaphore(PARALLEL)

    async def run(batch: list[Claim]) -> None:
        body = "\n\n".join(render_for_review(c, sources, texts) for c in batch)
        prompt = f"Judge each of these {len(batch)} claims.\n\n{body}"
        async with slots:
            try:
                answer, used = await gateway.generate(
                    name="verify",
                    system=prompts.VERIFY,
                    prompt=prompt,
                    schema=Verdicts,
                    effort="medium",
                )
            except ModelError as exc:
                log.warning("verify.batch_failed", error=str(exc))
                failures.update({c.id: _UNREAD for c in batch})
                return
        usage.add(used)
        asked = {c.id for c in batch}
        verdicts.update({v.claim_id: v for v in answer.verdicts if v.claim_id in asked})
        failures.update(dict.fromkeys(asked - verdicts.keys(), "the checker gave no verdict"))

    # Same-source claims go together, so each page's text is read once.
    by_source: dict[str, list[Claim]] = defaultdict(list)
    for claim in claims:
        by_source[claim.citations[0].source_id].append(claim)
    ordered = [c for group in by_source.values() for c in group]
    await asyncio.gather(*(run(ordered[i : i + BATCH]) for i in range(0, len(ordered), BATCH)))
    return verdicts, failures, usage


def settle(
    claim: Claim,
    verdicts: dict[str, ClaimVerdict],
    failures: dict[str, str],
    sources: dict[str, Source],
    texts: dict[str, str],
) -> Claim:
    """Fold one verdict into its claim."""
    found = verdicts.get(claim.id)
    if found is None:
        return apply_verdict(claim, None, failures.get(claim.id, ""), sources)
    if found.verdict is Verdict.PARTIAL:
        exact = narrow(claim, found.exact_statement, found.exact_quote, found.reason, texts)
        if exact is not None:
            return exact
    return apply_verdict(claim, found.verdict, found.reason, sources)


async def verify(ws: Workspace, gateway: ModelGateway) -> tuple[dict[str, Any], Usage]:
    usable = [c for c in ws.claims.values() if c.usable]
    probes = {i for i, s in ws.sources.items() if s.kind is SourceKind.PROBE}
    # After an interruption only the claims nobody has read yet are read, not all of them again.
    settled = {
        c.id for c in usable if any(k.gate == READING and k.detail != _UNREAD for k in c.checks)
    }
    usable = [
        c.model_copy(update={"checks": [k for k in c.checks if k.detail != _UNREAD]})
        for c in usable
    ]
    readable = [
        c
        for c in usable
        if c.id not in settled and not {x.source_id for x in c.citations} <= probes
    ]
    verdicts, failures, usage = await judge(readable, ws.sources, ws.texts, gateway)

    judged = [
        c if c.id in settled else settle(c, verdicts, failures, ws.sources, ws.texts)
        for c in usable
    ]
    final = finalize(judged, ws.sources)
    await ws.replace_claims(final)
    for claim in final:
        await ws.emit(
            "claim.checked",
            {
                "id": claim.id,
                "status": claim.status,
                "confidence": claim.confidence,
                "statement": claim.statement,
                "reason": claim.checks[-1].detail if claim.checks else "",
            },
        )
    covered = {c.topic for c in final if c.usable}
    missing = [question for topic, question in KEY_TOPICS.items() if topic not in covered]
    summary = summarize(final).model_dump()
    unread = len([c for c in final if c.status is ClaimStatus.UNVERIFIED])
    return {"summary": summary, "missing_topics": missing, "unread": unread}, usage
