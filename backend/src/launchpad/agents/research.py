"""The three tool-using agents: identify the provider, read its docs, research its approval path."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from ..domain.authority import is_official, registrable_domain
from ..domain.guide import Category, OAuthSupport, ProviderProfile
from ..llm.gateway import AgentTask, ModelError, ModelGateway, Tool, ToolRefusal, Usage
from ..net.url_guard import BlockedUrl, check_hostname, normalize_url
from . import prompts
from .tools import claims_tool, fetch_tool, finish_tool, gap_tool, search_reporter
from .workspace import Workspace, url_key


class Alternative(BaseModel):
    name: str
    domain: str


class SubmitProfileInput(BaseModel):
    name: str = Field(max_length=80)
    domain: str = Field(description="Main domain, such as notion.com.")
    other_official_domains: list[str] = Field(default_factory=list, max_length=8)
    github_owner: str | None = Field(
        default=None, description="The provider's GitHub organisation, if you saw it."
    )
    category: Category
    summary: str = Field(max_length=240, description="What the product is, in one sentence.")
    oauth_support: OAuthSupport
    oauth_docs_url: str | None = None
    app_console_url: str | None = Field(
        default=None, description="Where a developer registers or manages an OAuth app."
    )
    alternatives: list[Alternative] = Field(default_factory=list, max_length=5)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "app"


def looks_like_site(query: str) -> bool:
    """Whether the developer typed an address rather than a name."""
    if re.search(r"\s", query.strip()) or "." not in query:
        return False
    try:
        normalize_url(query)
    except BlockedUrl:
        return False
    return True


async def identify(ws: Workspace, gateway: ModelGateway) -> tuple[dict[str, Any], Usage]:
    submitted: dict[str, Any] = {}
    settled: list[bool] = []
    site: str | None = None
    if looks_like_site(ws.query):
        site = normalize_url(ws.query)
        ws.known.add(url_key(site))

    async def submit(args: SubmitProfileInput) -> str:
        try:
            domain = check_hostname(registrable_domain(args.domain.removeprefix("https://")))
        except BlockedUrl as exc:
            raise ToolRefusal(f"{args.domain} is not a usable domain: {exc}") from exc
        if not any(registrable_domain(k.split("/")[2]) == domain for k in ws.known if "//" in k):
            raise ToolRefusal(
                f"Nothing you have searched or read is on {domain}. Find the site first."
            )
        accepted, unproven = ws.proven_domains(domain, args.other_official_domains)

        def official(url: str | None) -> str | None:
            return url if url and is_official(url, accepted) else None

        profile = ProviderProfile(
            name=args.name.strip(),
            slug=slugify(args.name),
            domain=domain,
            official_domains=accepted,
            repo_owners=[args.github_owner] if args.github_owner else [],
            category=args.category,
            summary=args.summary,
            oauth_support=args.oauth_support,
            docs_url=official(args.oauth_docs_url),
            portal_url=official(args.app_console_url),
        )
        await ws.set_profile(profile)
        submitted.update(
            profile=profile.model_dump(mode="json"),
            alternatives=[a.model_dump() for a in args.alternatives],
        )
        await ws.emit(
            "provider.identified",
            {
                "name": profile.name,
                "domain": profile.domain,
                "official_domains": accepted,
                "oauth_support": profile.oauth_support,
                "alternatives": submitted["alternatives"],
            },
        )
        # One more try to prove an extra domain is worth a page or two; after that, move on.
        settled.append(not unproven)
        if unproven and len(settled) < 2:
            names = ", ".join(unproven)
            return (
                f"Saved, but {names} is not treated as official: no page you read on "
                f"{domain} links to it. If it matters, fetch a page that does and submit again."
            )
        return "Saved. Stop here."

    target = f"the website {site}" if site else f"the app named: {ws.query}"
    outcome = await gateway.run_agent(
        AgentTask(
            name="identify",
            system=prompts.IDENTIFY,
            prompt=f"Identify {target}",
            tools=[
                fetch_tool(ws),
                Tool(
                    "submit_profile",
                    "Hand in the provider's identity.",
                    SubmitProfileInput,
                    submit,
                ),
            ],
            max_turns=12,
            max_searches=5,
            effort="low",
            on_search=search_reporter(ws),  # type: ignore[arg-type]
            is_done=lambda: any(settled) or len(settled) >= 2,
        )
    )
    if not submitted:
        raise ModelError(f"could not identify {ws.query!r} as a product", retryable=False)
    return submitted, outcome.usage


def _brief(ws: Workspace) -> str:
    profile = ws.profile
    assert profile is not None
    lines = [
        f"Provider: {profile.name} ({profile.domain}). {profile.summary}",
        f"Official domains: {', '.join(profile.official_domains)}",
        f"First impression of OAuth support: {profile.oauth_support}. Confirm or correct it.",
    ]
    if profile.docs_url:
        lines.append(f"OAuth documentation: {profile.docs_url}")
    if profile.portal_url:
        lines.append(f"App console: {profile.portal_url}")
    read = list(ws.sources.values())
    if read:
        lines.append("\nAlready retrieved; fetching these again is free:")
        lines += [f"- {s.id} {s.title}: {s.url}" for s in read]
    claims = [c for c in ws.claims.values() if c.usable]
    if claims:
        lines.append("\nAlready recorded; do not repeat:")
        lines += [f"- {c.id} [{c.topic}] {c.statement}" for c in claims]
    return "\n".join(lines)


async def _investigate(
    ws: Workspace, gateway: ModelGateway, *, name: str, system: str, turns: int, searches: int
) -> tuple[dict[str, Any], Usage]:
    ws = ws.for_agent(name)
    summary: list[str] = []
    before = set(ws.claims)
    outcome = await gateway.run_agent(
        AgentTask(
            name=name,
            system=system,
            prompt=_brief(ws),
            tools=[
                fetch_tool(ws),
                claims_tool(ws, name),
                gap_tool(ws, name),
                finish_tool(summary.append),
            ],
            max_turns=turns,
            max_searches=searches,
            effort="medium",
            on_search=search_reporter(ws),  # type: ignore[arg-type]
            is_done=lambda: bool(summary),
        )
    )
    found = [c.id for c in ws.claims.values() if c.id not in before and c.recorded_by == name]
    if not found and not ws.gaps:
        raise ModelError(f"{name}: no findings were recorded", retryable=True)
    return {
        "claims": found,
        "summary": summary[0] if summary else "",
        "ended": outcome.ended,
    }, outcome.usage


async def research_docs(ws: Workspace, gateway: ModelGateway) -> tuple[dict[str, Any], Usage]:
    return await _investigate(ws, gateway, name="docs", system=prompts.DOCS, turns=30, searches=8)


async def research_approval(ws: Workspace, gateway: ModelGateway) -> tuple[dict[str, Any], Usage]:
    return await _investigate(
        ws, gateway, name="approval", system=prompts.APPROVAL, turns=30, searches=10
    )
