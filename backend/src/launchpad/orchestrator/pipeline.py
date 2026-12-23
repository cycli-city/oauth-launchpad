"""The research pipeline as a graph.

    identify ─ discover ─┬─ docs ─── probe ─┬─ verify ─ synthesize
                         └─ approval ───────┘

`docs` and `approval` read different pages for different questions, so they run side by side.
`probe` waits for `docs` because it calls the endpoints that agent finds.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from ..agents.probe import discover, probe
from ..agents.research import identify, research_approval, research_docs
from ..agents.synthesis import synthesize
from ..agents.verify import verify
from ..agents.workspace import Workspace
from ..db.guides import publish
from ..db.session import SessionFactory
from ..domain.guide import Observation, ProviderProfile
from ..llm.gateway import ModelError, ModelGateway, Usage
from .graph import Node, NodeResult

# Fewer facts than this cannot answer the questions a guide exists for.
MIN_CLAIMS = 5


@dataclass
class RunContext:
    run_id: uuid.UUID
    ws: Workspace
    gateway: ModelGateway
    sessions: SessionFactory
    probes_enabled: bool = True
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)

    def restore(self) -> None:
        """Put back in-memory state that checkpointed nodes would have set."""
        if "identify" in self.outputs:
            self.ws.profile = ProviderProfile.model_validate(self.outputs["identify"]["profile"])
        for key in ("discover", "probe"):
            for raw in self.outputs.get(key, {}).get("observations", []):
                self.ws.observations.append(Observation.model_validate(raw))


def _result(output: dict[str, Any], usage: Usage | None = None) -> NodeResult:
    return NodeResult(output, usage.as_dict() if usage else {})


async def _identify(ctx: RunContext) -> NodeResult:
    return _result(*await identify(ctx.ws, ctx.gateway))


async def _discover(ctx: RunContext) -> NodeResult:
    return await _observed(ctx, discover)


async def _probe(ctx: RunContext) -> NodeResult:
    return await _observed(ctx, probe)


async def _observed(ctx: RunContext, step: Any) -> NodeResult:
    if not ctx.probes_enabled:
        return _result({"disabled": True, "observations": []})
    before = len(ctx.ws.observations)
    output = await step(ctx.ws)
    seen = ctx.ws.observations[before:]
    return _result({**output, "observations": [o.model_dump(mode="json") for o in seen]})


async def _docs(ctx: RunContext) -> NodeResult:
    return _result(*await research_docs(ctx.ws, ctx.gateway))


async def _approval(ctx: RunContext) -> NodeResult:
    return _result(*await research_approval(ctx.ws, ctx.gateway))


async def _verify(ctx: RunContext) -> NodeResult:
    return _result(*await verify(ctx.ws, ctx.gateway))


async def _synthesize(ctx: RunContext) -> NodeResult:
    usable = sum(c.usable for c in ctx.ws.claims.values())
    if usable < MIN_CLAIMS:
        raise ModelError(
            f"only {usable} facts could be backed with evidence, which is too few for a guide"
        )
    missing = ctx.outputs.get("verify", {}).get("missing_topics", [])
    guide, usage = await synthesize(
        ctx.ws,
        ctx.gateway,
        run_id=str(ctx.run_id),
        missing_topics=missing,
        editor_brief=ctx.outputs.get("identify", {}).get("editor_brief", ""),
        failed_nodes=list(ctx.failed),
    )
    async with ctx.sessions.begin() as session:
        slug = await publish(session, guide, ctx.run_id)
    await ctx.ws.emit("guide.published", {"slug": slug, "verdict": guide.verdict})
    return _result({"slug": slug}, usage)


PIPELINE: tuple[Node[RunContext], ...] = (
    Node("identify", "Identify the provider", _identify, timeout=300, attempts=2),
    Node("discover", "Read published metadata", _discover, needs=("identify",), timeout=90),
    Node(
        "docs",
        "Research app setup",
        _docs,
        needs=("identify",),
        after=("discover",),
        timeout=600,
        attempts=2,
    ),
    Node(
        "approval",
        "Research approval",
        _approval,
        needs=("identify",),
        after=("discover",),
        timeout=600,
        attempts=2,
    ),
    Node(
        "probe",
        "Try the endpoints",
        _probe,
        needs=("identify",),
        # `discover` as well: on a resumed run `docs` may be done before `discover` starts.
        after=("discover", "docs"),
        timeout=120,
    ),
    Node(
        "verify",
        "Challenge every claim",
        _verify,
        needs=("identify",),
        after=("docs", "approval", "probe"),
        timeout=420,
        attempts=2,
    ),
    # Runs even if `verify` failed: its claims then stay unverified, and the guide says so.
    Node(
        "synthesize",
        "Write the guide",
        _synthesize,
        needs=("identify",),
        after=("verify",),
        timeout=900,
        attempts=2,
    ),
)
LABELS = {n.key: n.label for n in PIPELINE}
