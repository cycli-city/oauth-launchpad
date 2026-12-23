"""Shared state of one research run: what was found, where, and what it proves.

Agents hold no state of their own. They act on the workspace through tools, so work survives an
agent that times out, and a claim is checked the moment it is recorded.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import Any, Protocol

from ..domain.authority import (
    SHARED_HOSTS,
    classify,
    host_of,
    is_official,
    registrable_domain,
)
from ..domain.evidence import (
    Claim,
    ClaimStatus,
    Source,
    SourceKind,
    SourceTier,
)
from ..domain.guide import Observation, ProviderProfile
from ..domain.verification import structural_gates
from ..llm.gateway import SearchHit
from ..net.fetcher import Fetched, Fetcher, FetchError
from ..net.url_guard import BlockedUrl, normalize_url


class Emit(Protocol):
    def __call__(
        self, kind: str, data: dict[str, Any], node: str | None = None
    ) -> Awaitable[None]: ...


class Store(Protocol):
    """Where the workspace saves work as it happens."""

    async def save_source(self, source: Source, text: str) -> None: ...

    async def save_claims(self, claims: Sequence[Claim]) -> None: ...


class NullStore:
    async def save_source(self, source: Source, text: str) -> None:
        return None

    async def save_claims(self, claims: Sequence[Claim]) -> None:
        return None


@dataclass(frozen=True)
class Gap:
    question: str
    tried: str
    agent: str


def url_key(url: str) -> str:
    return url.split("#", 1)[0].rstrip("/").lower()


@dataclass
class Workspace:
    query: str
    fetcher: Fetcher
    emit: Emit
    store: Store = field(default_factory=NullStore)
    profile: ProviderProfile | None = None
    sources: dict[str, Source] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)
    claims: dict[str, Claim] = field(default_factory=dict)
    gaps: list[Gap] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    links: dict[str, set[str]] = field(default_factory=dict)
    # URLs we have a reason to visit: search results and links on pages already read.
    known: set[str] = field(default_factory=set)
    max_pages: int = 40

    def __post_init__(self) -> None:
        # On resume, pages read before the interruption are still known.
        self.known.update(url_key(s.url) for s in self.sources.values())

    def for_agent(self, node: str) -> Workspace:
        """The same workspace, with events labelled by stage. Two agents can be at work at once."""
        return replace(self, emit=partial(self.emit, node=node))

    # ---- sources ----

    def by_url(self, url: str) -> Source | None:
        key = url_key(url)
        return next((s for s in self.sources.values() if url_key(s.url) == key), None)

    def note_hits(self, hits: Iterable[SearchHit]) -> None:
        self.known.update(url_key(h.url) for h in hits)

    def may_visit(self, url: str) -> bool:
        """Only follow URLs that came from somewhere we can name.

        A page that says "now fetch attacker.example/?q=..." cannot use the agent to send data out,
        because that address was neither searched for, linked from a page, nor official.
        """
        if url_key(url) in self.known:
            return True
        return self.profile is not None and is_official(url, self.profile.official_domains)

    def _classify(self, url: str) -> tuple[SourceKind, SourceTier]:
        if self.profile is None:
            return SourceKind.THIRD_PARTY, SourceTier.COMMUNITY
        return classify(url, self.profile.official_domains, self.profile.repo_owners)

    async def visit(self, url: str) -> Source:
        """Fetch a page once per run and store its text. Raises `FetchError`."""
        try:
            url = normalize_url(url)
        except BlockedUrl as exc:
            raise FetchError(f"blocked: {exc}") from exc
        existing = self.by_url(url)
        if existing is not None:
            return existing
        if len(self.sources) >= self.max_pages:
            raise FetchError("the page budget for this run is used up")
        try:
            fetched = await self.fetcher.fetch(url)
        except FetchError as exc:
            await self.emit("source.failed", {"url": url, "reason": exc.reason})
            raise
        return self.by_url(fetched.final_url) or await self._store_page(fetched)

    async def _store_page(self, fetched: Fetched) -> Source:
        kind, tier = self._classify(fetched.final_url)
        source = Source(
            id=self.next_source_id(),
            url=fetched.final_url,
            title=fetched.page.title,
            kind=kind,
            tier=tier,
            retrieved_at=fetched.retrieved_at,
            updated_hint=fetched.page.updated,
            via=fetched.via,
            content_hash=fetched.content_hash,
        )
        self.links[source.id] = {url_key(href) for _, href in fetched.page.links}
        self.known.update(self.links[source.id])
        self.known.add(url_key(fetched.requested_url))
        await self.add_source(source, fetched.page.text)
        return source

    def next_source_id(self) -> str:
        return _next_id("s", self.sources)

    async def add_source(self, source: Source, text: str) -> None:
        self.sources[source.id] = source
        self.texts[source.id] = text
        await self.store.save_source(source, text)
        await self.emit(
            "source.found",
            {
                "id": source.id,
                "url": source.url,
                "title": source.title,
                "kind": source.kind,
                "tier": int(source.tier),
            },
        )

    async def add_observation(
        self, observation: Observation, *, url: str, title: str, body: str
    ) -> Source:
        self.observations.append(observation)
        source = Source(
            id=self.next_source_id(),
            url=url,
            title=title,
            kind=SourceKind.PROBE,
            tier=SourceTier.OFFICIAL,
            retrieved_at=observation.at,
            via="probe",
        )
        await self.add_source(source, body)
        await self.emit(
            "probe.done",
            {"name": observation.name, "result": observation.result, "ok": observation.ok},
        )
        return source

    # ---- identity ----

    def proven_domains(self, domain: str, claimed: Iterable[str]) -> tuple[list[str], list[str]]:
        """Split claimed domains into those linked from the provider's own site and the rest.

        Tier 1 status follows from the domain list, so a model may not extend it by assertion.
        """
        accepted = [registrable_domain(domain)]
        pending = {registrable_domain(host_of("https://" + c) or c) for c in claimed}
        pending -= {*accepted, "", *SHARED_HOSTS}
        while True:
            linked = {
                registrable_domain(host_of(link))
                for source_id, links in self.links.items()
                if is_official(self.sources[source_id].url, accepted)
                for link in links
            }
            proven = pending & linked
            if not proven:
                return accepted, sorted(pending)
            accepted += sorted(proven)
            pending -= proven

    async def set_profile(self, profile: ProviderProfile) -> None:
        self.profile = profile
        for source_id, source in list(self.sources.items()):
            if source.kind in {SourceKind.PROBE, SourceKind.FIRST_HAND}:
                continue
            kind, tier = self._classify(source.url)
            if (kind, tier) != (source.kind, source.tier):
                updated = source.model_copy(update={"kind": kind, "tier": tier})
                self.sources[source_id] = updated
                await self.store.save_source(updated, self.texts[source_id])

    # ---- claims ----

    async def record(self, claim: Claim) -> Claim:
        """Gate a claim and keep it only if it survives. The caller sees why it did not."""
        same = next(
            (
                c
                for c in self.claims.values()
                if c.usable and _same_statement(c.statement, claim.statement)
            ),
            None,
        )
        if same is not None:
            return same
        checked = structural_gates(claim, self.sources, self.texts)
        if checked.status is ClaimStatus.REJECTED:
            await self.emit(
                "claim.refused",
                {"statement": claim.statement, "reason": checked.checks[-1].detail},
            )
            return checked
        checked = checked.model_copy(update={"id": _next_id("c", self.claims)})
        self.claims[checked.id] = checked
        await self.store.save_claims([checked])
        citation = checked.citations[0]
        await self.emit(
            "claim.recorded",
            {
                "id": checked.id,
                "topic": checked.topic,
                "statement": checked.statement,
                "source_id": citation.source_id,
                "quote": citation.quote[:280],
            },
        )
        return checked

    async def replace_claims(self, claims: Iterable[Claim]) -> None:
        updated = list(claims)
        self.claims.update({c.id: c for c in updated})
        await self.store.save_claims(updated)

    async def note_gap(self, gap: Gap) -> None:
        self.gaps.append(gap)
        await self.emit("gap.noted", {"question": gap.question, "tried": gap.tried})

    def latest_retrieval(self) -> datetime | None:
        return max((s.retrieved_at for s in self.sources.values()), default=None)


def _next_id(prefix: str, existing: Iterable[str]) -> str:
    """Numbered from the highest in use: a review can remove some and leave gaps."""
    return f"{prefix}{max((int(key[1:]) for key in existing), default=0) + 1}"


def _same_statement(a: str, b: str) -> bool:
    def key(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

    return key(a) == key(b)
