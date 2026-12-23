"""Wires settings to the parts that do the work. Shared by the API, the worker and the CLI."""

from __future__ import annotations

import os
from dataclasses import dataclass

import structlog
from anthropic import AsyncAnthropic

from .config import Settings
from .db.session import SessionFactory
from .llm.anthropic_gateway import AnthropicGateway
from .llm.claude_code_gateway import ClaudeCodeGateway
from .llm.gateway import ModelError, ModelGateway
from .net.fetcher import Fetcher, PinnedTransport
from .net.url_guard import UrlGuard
from .orchestrator.worker import Worker

log = structlog.get_logger(__name__)


def make_fetcher(settings: Settings, gateway: ModelGateway | None) -> Fetcher:
    proxy = settings.egress_proxy
    return Fetcher(
        UrlGuard(trust_proxy=proxy is not None),
        transport=None if proxy else PinnedTransport(),
        proxy=proxy,
        reader=gateway,
    )


async def make_gateway(settings: Settings) -> tuple[ModelGateway | None, str | None]:
    """The configured gateway, or None and a reason that can be shown to a visitor."""
    choice = settings.model_gateway
    if choice == "off":
        return None, "Live research is turned off on this deployment."
    key = settings.anthropic_api_key
    if choice == "anthropic" or (choice == "auto" and key):
        client = AsyncAnthropic(api_key=key.get_secret_value() if key else None, max_retries=3)
        try:
            return await AnthropicGateway.create(client, settings.model), None
        except ModelError as exc:
            log.error("gateway.unavailable", error=str(exc))
            return None, "Live research is unavailable: the model API could not be used."
    if choice == "claude_code":
        try:
            return ClaudeCodeGateway(
                os.environ.get("CLAUDE_BINARY", "claude"), settings.model
            ), None
        except ModelError as exc:
            return None, f"Live research is unavailable: {exc}."
    return None, "Live research needs a model API key, and none is configured here."


@dataclass
class Runtime:
    gateway: ModelGateway | None
    reason: str | None
    fetcher: Fetcher
    worker: Worker | None

    @classmethod
    async def create(cls, settings: Settings, sessions: SessionFactory) -> Runtime:
        gateway, reason = await make_gateway(settings)
        fetcher = make_fetcher(settings, gateway)
        worker = (
            Worker(
                sessions,
                gateway,
                fetcher,
                concurrency=settings.worker_concurrency,
                lease_seconds=settings.lease_seconds,
                probes_enabled=settings.probes_enabled,
            )
            if gateway
            else None
        )
        return cls(gateway, reason, fetcher, worker)

    async def aclose(self) -> None:
        await self.fetcher.aclose()
        if self.gateway:
            await self.gateway.aclose()
