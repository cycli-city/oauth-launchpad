"""Runs agents on the Anthropic Messages API with a loop we own.

The loop is ours, not the SDK's tool runner, because the pipeline needs per-call checks, a hard turn
budget and search results as events. History is append-only: the API rejects edited history.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import anthropic
import structlog
from anthropic import AsyncAnthropic
from pydantic import BaseModel, ValidationError

from .gateway import (
    AgentOutcome,
    AgentTask,
    Effort,
    ModelError,
    SearchHit,
    Usage,
    strict_schema,
)

log = structlog.get_logger(__name__)

AGENT_MAX_TOKENS = 16_000
GENERATE_MAX_TOKENS = 64_000
MAX_PAUSES = 5
# The basic search tool returns every result as its own block. Newer variants filter results inside
# a sandbox first, which would hide sources this product promises to show.
SEARCH_TOOL = "web_search_20250305"
READER_TOOL = "web_fetch_20250910"
_MODEL_FAMILY = "claude-opus"


def _usage(message: Any) -> Usage:
    raw = message.usage
    server = getattr(raw, "server_tool_use", None)
    return Usage(
        turns=1,
        input_tokens=raw.input_tokens + (raw.cache_creation_input_tokens or 0),
        output_tokens=raw.output_tokens,
        cache_read_tokens=raw.cache_read_input_tokens or 0,
        searches=getattr(server, "web_search_requests", 0) or 0,
    )


def _wrap(exc: anthropic.APIError) -> ModelError:
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return ModelError("the model API rejected the configured credentials")
    if isinstance(exc, anthropic.RateLimitError):
        return ModelError("the model API is rate limiting requests", retryable=True)
    if isinstance(exc, anthropic.APIConnectionError):
        return ModelError("could not reach the model API", retryable=True)
    if isinstance(exc, anthropic.APIStatusError) and "credit balance" in exc.message.lower():
        return ModelError("the model API account is out of credit")
    if isinstance(exc, anthropic.APIStatusError):
        return ModelError(
            f"the model API returned HTTP {exc.status_code}", retryable=exc.status_code >= 500
        )
    return ModelError("the model API request failed")


class AnthropicGateway:
    def __init__(self, client: AsyncAnthropic, model: str) -> None:
        self._client = client
        self._model = model
        self.label = model

    @classmethod
    async def create(cls, client: AsyncAnthropic, model: str | None) -> AnthropicGateway:
        """Use the pinned model, or the newest one in the family if none is pinned."""
        if model:
            return cls(client, model)
        try:
            page = await client.models.list(limit=100)
        except anthropic.APIError as exc:
            raise _wrap(exc) from exc
        family = [m for m in page.data if m.id.startswith(_MODEL_FAMILY)]
        if not family:
            raise ModelError("no suitable model is available to this key; set LAUNCHPAD_MODEL")
        chosen = max(family, key=lambda m: m.created_at)
        log.info("model.resolved", model=chosen.id)
        return cls(client, chosen.id)

    async def aclose(self) -> None:
        await self._client.close()

    async def run_agent(self, task: AgentTask) -> AgentOutcome:
        tools: list[Any] = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_model.model_json_schema(),
            }
            for t in task.tools
        ]
        if task.max_searches:
            tools.append({"type": SEARCH_TOOL, "name": "web_search", "max_uses": task.max_searches})
        by_name = {t.name: t for t in task.tools}
        messages: list[Any] = [{"role": "user", "content": task.prompt}]
        usage = Usage()
        pauses = 0
        final_text = ""
        while usage.turns < task.max_turns:
            try:
                response = await self._client.messages.create(
                    model=self._model,
                    max_tokens=AGENT_MAX_TOKENS,
                    system=task.system,
                    tools=tools,
                    messages=messages,
                    output_config={"effort": task.effort},
                    cache_control={"type": "ephemeral"},
                )
            except anthropic.APIError as exc:
                raise _wrap(exc) from exc
            usage.add(_usage(response))
            await self._report_searches(task, response.content)
            messages.append({"role": "assistant", "content": response.content})
            texts = [b.text for b in response.content if b.type == "text"]
            final_text = texts[-1] if texts else final_text

            if response.stop_reason == "end_turn":
                return AgentOutcome(usage, "finished", final_text)
            if response.stop_reason == "pause_turn":
                pauses += 1
                if pauses > MAX_PAUSES:
                    raise ModelError("the search tool kept pausing", retryable=True)
                continue
            if response.stop_reason != "tool_use":
                # A truncated or refused turn may hold half a tool call, so none of it may run.
                raise ModelError(
                    f"the model stopped early ({response.stop_reason})",
                    retryable=response.stop_reason != "refusal",
                )
            calls = [b for b in response.content if b.type == "tool_use"]
            left = task.max_turns - usage.turns
            results = await asyncio.gather(*(self._call(by_name, c) for c in calls))
            if left <= 3:
                # Goes inside the last result: a turn that answers tools may hold only results.
                results[-1]["content"] += f"\n\n[{left} turns left. Record what you have now.]"
            messages.append({"role": "user", "content": results})
            if task.is_done():
                return AgentOutcome(usage, "finished", final_text)
        return AgentOutcome(usage, "turn_limit", final_text)

    @staticmethod
    async def _call(tools: dict[str, Any], block: Any) -> dict[str, Any]:
        tool = tools.get(block.name)
        text, failed = (
            await tool.call(block.input) if tool else (f"No tool named {block.name}.", True)
        )
        return {
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": text,
            "is_error": failed,
        }

    @staticmethod
    async def _report_searches(task: AgentTask, content: list[Any]) -> None:
        if task.on_search is None:
            return
        queries = {
            b.id: str(b.input.get("query", ""))
            for b in content
            if b.type == "server_tool_use" and isinstance(b.input, dict)
        }
        for block in content:
            # On failure `content` is an error object rather than a list.
            if block.type == "web_search_tool_result" and isinstance(block.content, list):
                hits = [SearchHit(r.title, r.url) for r in block.content]
                await task.on_search(queries.get(block.tool_use_id, ""), hits)

    async def generate[T: BaseModel](
        self, *, name: str, system: str, prompt: str, schema: type[T], effort: Effort = "medium"
    ) -> tuple[T, Usage]:
        output_config: Any = {
            "effort": effort,
            "format": {"type": "json_schema", "schema": strict_schema(schema)},
        }
        try:
            async with self._client.messages.stream(
                model=self._model,
                max_tokens=GENERATE_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config=output_config,
            ) as stream:
                message = await stream.get_final_message()
        except anthropic.APIError as exc:
            raise _wrap(exc) from exc
        if message.stop_reason != "end_turn":
            raise ModelError(
                f"{name}: no usable answer ({message.stop_reason})",
                retryable=message.stop_reason != "refusal",
            )
        text = next((b.text for b in reversed(message.content) if b.type == "text"), "")
        try:
            return schema.model_validate(json.loads(text)), _usage(message)
        except (ValueError, ValidationError) as exc:
            raise ModelError(
                f"{name}: the answer did not match its schema", retryable=True
            ) from exc

    async def read(self, url: str) -> tuple[str, str] | None:
        """Raw page text through the API's own fetcher, for pages we cannot read directly."""
        tools: list[Any] = [
            {
                "type": READER_TOOL,
                "name": "web_fetch",
                "max_uses": 1,
                "max_content_tokens": 40_000,
            }
        ]
        try:
            message = await self._client.messages.create(
                model=self._model,
                max_tokens=1024,
                messages=[
                    {"role": "user", "content": f"Fetch {url} and then reply with only: done"}
                ],
                tools=tools,
                output_config={"effort": "low"},
            )
        except anthropic.APIError as exc:
            log.warning("reader.failed", url=url, error=type(exc).__name__)
            return None
        for block in message.content:
            if block.type != "web_fetch_tool_result":
                continue
            document = getattr(block.content, "content", None)
            data = getattr(getattr(document, "source", None), "data", None)
            if isinstance(data, str) and document is not None and len(data) > 200:
                return document.title or url, data
        return None
