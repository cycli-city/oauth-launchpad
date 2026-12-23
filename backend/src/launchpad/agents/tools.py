"""The tools research agents act through. Each enforces its rule rather than trusting a prompt."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from pydantic import BaseModel, Field

from ..domain.evidence import Citation, Claim, ClaimStatus, Modality, Topic
from ..domain.quotes import MAX_QUOTE_CHARS
from ..llm.gateway import SearchHit, Tool, ToolRefusal
from ..net.extract import passages
from ..net.fetcher import FetchError
from .workspace import Gap, Workspace

MAX_LINKS_SHOWN = 40


class FetchPageInput(BaseModel):
    url: str = Field(description="Address from a search result or a link on a page you have read.")
    looking_for: str = Field(
        description="Key terms you need from the page. Long pages are cut down to matching parts."
    )


class QuoteInput(BaseModel):
    source_id: str = Field(description="The page's id, such as s3.")
    quote: str = Field(
        max_length=MAX_QUOTE_CHARS, description="Copied verbatim from that page. No ellipses."
    )


class ClaimInput(BaseModel):
    topic: Topic
    statement: str = Field(min_length=10, max_length=400)
    modality: Modality
    evidence: list[QuoteInput] = Field(min_length=1, max_length=3)
    value: str | None = Field(
        default=None, description="For endpoint topics: the bare URL. Otherwise omit."
    )
    applies_to: str | None = Field(
        default=None,
        description="Only if the claim holds for one flow, app type or environment: name it.",
    )


class RecordClaimsInput(BaseModel):
    claims: list[ClaimInput] = Field(min_length=1, max_length=12)


class NoteGapInput(BaseModel):
    question: str = Field(description="What a developer would want to know, as a question.")
    tried: str = Field(description="Where you looked, in one sentence.")


class FinishInput(BaseModel):
    summary: str = Field(description="One sentence on what you established.")


def fetch_tool(ws: Workspace) -> Tool:
    async def fetch(args: FetchPageInput) -> str:
        if not ws.may_visit(args.url):
            raise ToolRefusal(
                "Not fetched: this address did not come from a search result, a page you read, or "
                "the provider's own domains. Search for the page first."
            )
        try:
            source = await ws.visit(args.url)
        except FetchError as exc:
            raise ToolRefusal(f"Could not read {args.url}: {exc.reason}") from exc
        text = passages(ws.texts[source.id], args.looking_for)
        links = sorted(ws.links.get(source.id, set()))[:MAX_LINKS_SHOWN]
        related = "\n".join(links)
        return (
            f'<page source_id="{source.id}" url="{source.url}" tier="{int(source.tier)}">\n'
            f"# {source.title}\n\n{text}\n</page>\n\nLinks on this page:\n{related}"
        )

    return Tool(
        "fetch_page",
        "Read a web page. Returns its text with a source_id to cite. Use a narrower looking_for "
        "to get other parts of a long page; reading the same page again is free.",
        FetchPageInput,
        fetch,
    )


def claims_tool(ws: Workspace, agent: str) -> Tool:
    async def record(args: RecordClaimsInput) -> str:
        lines: list[str] = []
        for item in args.claims:
            claim = Claim(
                id="pending",
                topic=item.topic,
                statement=item.statement,
                modality=item.modality,
                citations=[Citation(source_id=e.source_id, quote=e.quote) for e in item.evidence],
                value=item.value,
                applies_to=item.applies_to,
                recorded_by=agent,
            )
            saved = await ws.record(claim)
            if saved.status is ClaimStatus.REJECTED:
                lines.append(f"REFUSED: {item.statement}\n  Reason: {saved.checks[-1].detail}")
            else:
                note = "" if saved.checks[-1].passed else f" ({saved.checks[-1].detail})"
                lines.append(f"{saved.id} recorded{note}")
        return "\n".join(lines)

    return Tool(
        "record_claims",
        "Record facts with their evidence. Each quote is checked against the stored page at once; "
        "a refused claim comes back with the reason so you can fix the quote or drop the claim.",
        RecordClaimsInput,
        record,
    )


def gap_tool(ws: Workspace, agent: str) -> Tool:
    async def note(args: NoteGapInput) -> str:
        await ws.note_gap(Gap(args.question, args.tried, agent))
        return "Noted."

    return Tool(
        "note_gap",
        "Record something important that you looked for and could not establish.",
        NoteGapInput,
        note,
    )


def finish_tool(done: Callable[[str], None]) -> Tool:
    async def finish(args: FinishInput) -> str:
        done(args.summary)
        return "Done. Stop here."

    return Tool("finish", "Call when your list is covered.", FinishInput, finish)


def search_reporter(ws: Workspace) -> Callable[[str, Sequence[SearchHit]], object]:
    async def report(query: str, hits: Sequence[SearchHit]) -> None:
        ws.note_hits(hits)
        await ws.emit(
            "search.done",
            {"query": query, "results": [{"title": h.title, "url": h.url} for h in hits[:8]]},
        )

    return report
