"""Re-checks curated guides against the live web and writes the verification report."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ..agents.probe import discover, probe
from ..agents.verify import judge, settle
from ..agents.workspace import Workspace
from ..domain.evidence import Claim, ClaimStatus, QuoteMatch, Source, SourceKind
from ..domain.quotes import locate
from ..domain.verification import finalize, structural_gates
from ..llm.gateway import ModelGateway
from ..net.fetcher import Fetcher, FetchError
from .bundle import Bundle

_LOCAL = frozenset({SourceKind.PROBE, SourceKind.FIRST_HAND})


@dataclass
class Recheck:
    bundle: Bundle
    texts: dict[str, str] = field(default_factory=dict)
    unreachable: dict[str, str] = field(default_factory=dict)
    # Claim ids whose quote is no longer on the page.
    missing: list[str] = field(default_factory=list)
    found: int = 0


async def recheck(bundle: Bundle, fetcher: Fetcher) -> Recheck:
    """Fetch every cited page again and look for every quote. Uses no model."""
    result = Recheck(bundle)
    for source in bundle.sources:
        if source.kind in _LOCAL:
            continue
        try:
            result.texts[source.id] = (await fetcher.fetch(source.url)).page.text
        except FetchError as exc:
            result.unreachable[source.id] = exc.reason
    for claim in bundle.claims:
        if not claim.usable:
            continue
        for citation in claim.citations:
            text = result.texts.get(citation.source_id)
            if text is None:
                continue
            if locate(citation.quote, text).match is QuoteMatch.NOT_FOUND:
                result.missing.append(claim.id)
            else:
                result.found += 1
    return result


async def rejudge(state: Recheck, gateway: ModelGateway) -> list[Claim]:
    """Run every gate again from nothing, with a fresh independent reading."""
    bundle = state.bundle
    sources: dict[str, Source] = {s.id: s for s in bundle.sources}
    keep: list[Claim] = []
    fresh: list[Claim] = []
    for claim in bundle.claims:
        kinds = {sources[c.source_id].kind for c in claim.citations}
        unread = any(c.source_id in state.unreachable for c in claim.citations)
        if not claim.usable or kinds <= {SourceKind.PROBE} or unread:
            # A page we cannot open today is not evidence against what it said before.
            keep.append(claim)
            continue
        blank = claim.model_copy(update={"checks": [], "status": ClaimStatus.UNVERIFIED})
        fresh.append(structural_gates(blank, sources, state.texts))
    readable = [
        c
        for c in fresh
        if c.usable and not {x.source_id for x in c.citations} <= _first_hand(sources)
    ]
    verdicts, failures, _ = await judge(readable, sources, state.texts, gateway)
    judged = []
    for claim in fresh:
        if claim not in readable:
            judged.append(claim)
            continue
        judged.append(settle(claim, verdicts, failures, sources, state.texts))
    order = {c.id: i for i, c in enumerate(bundle.claims)}
    return sorted(finalize([*keep, *judged], sources), key=lambda c: order[c.id])


def _first_hand(sources: dict[str, Source]) -> set[str]:
    return {i for i, s in sources.items() if s.kind is SourceKind.FIRST_HAND}


async def probe_again(bundle: Bundle, fetcher: Fetcher) -> Bundle:
    """Repeat the metadata and endpoint checks, replacing the ones on file."""

    async def quiet(kind: str, data: dict[str, Any], node: str | None = None) -> None:
        return None

    cited = {c.source_id for claim in bundle.claims for c in claim.citations}
    kept = [s for s in bundle.sources if s.kind is not SourceKind.PROBE or s.id in cited]
    workspace = Workspace(
        query=bundle.provider.name,
        fetcher=fetcher,
        emit=quiet,
        profile=bundle.provider,
        sources={s.id: s for s in kept},
        claims={c.id: c for c in bundle.claims},
    )
    await discover(workspace)
    await probe(workspace)
    # Only what was seen is replaced. The claims, and so the guide's text, stay as reviewed.
    return bundle.model_copy(
        update={
            "observations": workspace.observations,
            "sources": list(workspace.sources.values()),
        }
    )


def report(results: dict[str, Recheck]) -> str:
    lines = [
        "# Verification report",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d} by `launchpad verify-library`, which fetches "
        "every cited page again and looks for every quote. Do not edit by hand.",
        "",
        "| Guide | Quotes found again | No longer found | Pages not reachable | Corrections |",
        "|---|---|---|---|---|",
    ]
    for slug, item in results.items():
        review = item.bundle.review
        lines.append(
            f"| [{item.bundle.provider.name}](#{slug}) | {item.found} | {len(item.missing)} | "
            f"{len(item.unreachable)} | {len(review.corrections) if review else 0} |"
        )
    lines += [
        "",
        "`verified`: quote found in an official source and an independent reading agreed. "
        "`observed`: seen by calling the provider. `reported`: no official source. "
        "`inferred`: the source points this way without saying it outright. "
        "`rejected`: failed a check, kept here for the record and not shown in the guide.",
    ]
    for slug, item in results.items():
        bundle = item.bundle
        sources = {s.id: s for s in bundle.sources}
        lines += ["", f'<a id="{slug}"></a>', "", f"## {bundle.provider.name}", ""]
        if bundle.review and bundle.review.corrections:
            lines += ["What the review corrected in the agents' work:", ""]
            lines += [f"- {c.what} {c.fix}" for c in bundle.review.corrections]
            lines.append("")
        if item.unreachable:
            lines += ["Pages that could not be read on this run:", ""]
            lines += [f"- {sources[i].url}: {why}" for i, why in item.unreachable.items()]
            lines.append("")
        if bundle.observations:
            lines += ["What was tried:", ""]
            lines += [f"- {o.request}: {o.result}" for o in bundle.observations]
            lines.append("")
        lines += ["| Claim | Source | Result | Notes |", "|---|---|---|---|"]
        for claim in bundle.claims:
            source = sources.get(claim.citations[0].source_id) if claim.citations else None
            link = f"[{_cell(source.title)}]({source.url})" if source else "none"
            note = claim.checks[-1].detail if claim.checks else ""
            if claim.id in item.missing:
                note = "Quote not found on the page today. " + note
            lines.append(f"| {_cell(claim.statement)} | {link} | {claim.status} | {_cell(note)} |")
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())
