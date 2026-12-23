"""Runs the same agents through a locally signed-in Claude Code, so a developer needs no API key.

For local use only: a deployment should use an API key. Our tools reach the CLI over a loopback
MCP endpoint that exists only while a task runs and needs that task's secret.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import shutil
import socket
import tempfile
from typing import Any

import structlog
import uvicorn
from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .gateway import (
    AgentOutcome,
    AgentTask,
    Effort,
    ModelError,
    SearchHit,
    Tool,
    Usage,
    strict_schema,
)

log = structlog.get_logger(__name__)

_SERVER = "launchpad"
_LINKS = re.compile(r"Links: (\[.*?\])\n", re.DOTALL)


class _ToolServer:
    """A minimal MCP server (JSON-RPC over HTTP) exposing one task's tools."""

    def __init__(self) -> None:
        self._tasks: dict[str, dict[str, Tool]] = {}
        self._server: uvicorn.Server | None = None
        self._serving: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self.port = 0

    async def start(self) -> None:
        async with self._lock:
            if self._server is not None:
                return
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
            app = Starlette(routes=[Route("/{secret}", self._handle, methods=["POST"])])
            server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
            server.install_signal_handlers = lambda: None  # type: ignore[attr-defined]
            self._serving = asyncio.create_task(server.serve(sockets=[sock]))
            async with asyncio.timeout(10):
                while not server.started:  # noqa: ASYNC110 - uvicorn exposes no event
                    await asyncio.sleep(0.02)
            self._server = server

    async def stop(self) -> None:
        if self._server is not None and self._serving is not None:
            self._server.should_exit = True
            await self._serving
            self._server = None

    def register(self, tools: dict[str, Tool]) -> str:
        secret = secrets.token_urlsafe(24)
        self._tasks[secret] = tools
        return secret

    def release(self, secret: str) -> None:
        self._tasks.pop(secret, None)

    async def _handle(self, request: Request) -> Response:
        tools = self._tasks.get(request.path_params["secret"])
        if tools is None:
            return Response(status_code=404)
        call = await request.json()
        method, params = call.get("method", ""), call.get("params") or {}
        if "id" not in call:
            return Response(status_code=202)
        result: dict[str, Any]
        if method == "initialize":
            result = {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": _SERVER, "version": "1"},
            }
        elif method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": t.name,
                        "description": t.description,
                        "inputSchema": t.input_model.model_json_schema(),
                    }
                    for t in tools.values()
                ]
            }
        elif method == "tools/call":
            tool = tools.get(params.get("name", ""))
            text, failed = (
                await tool.call(params.get("arguments") or {}) if tool else ("No such tool.", True)
            )
            result = {"content": [{"type": "text", "text": text}], "isError": failed}
        elif method == "ping":
            result = {}
        else:
            error = {"code": -32601, "message": "method not found"}
            return JSONResponse({"jsonrpc": "2.0", "id": call["id"], "error": error})
        return JSONResponse({"jsonrpc": "2.0", "id": call["id"], "result": result})


class ClaudeCodeGateway:
    def __init__(self, binary: str = "claude", model: str | None = None) -> None:
        path = shutil.which(binary)
        if path is None:
            raise ModelError("the claude command was not found")
        self._binary = path
        self._model = model
        self._server = _ToolServer()
        self.label = model or "claude-code"

    async def aclose(self) -> None:
        await self._server.stop()

    async def read(self, url: str) -> tuple[str, str] | None:
        # The CLI's fetch tool summarises pages, and a summary cannot be quoted as evidence.
        return None

    def _command(self, system: str, effort: Effort, *extra: str) -> list[str]:
        command = [
            self._binary,
            "-p",
            "--verbose",
            *("--output-format", "stream-json"),
            *("--system-prompt", system),
            *("--effort", effort),
            *("--setting-sources", ""),
            "--strict-mcp-config",
            "--no-session-persistence",
            *extra,
        ]
        return [*command, "--model", self._model] if self._model else command

    async def _run(self, command: list[str], prompt: str, on_event: Any) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="launchpad-") as cwd:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=cwd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=32 * 1024 * 1024,
            )
            final: dict[str, Any] | None = None
            try:
                assert process.stdin is not None
                assert process.stdout is not None
                process.stdin.write(prompt.encode())
                await process.stdin.drain()
                process.stdin.close()
                async for line in process.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if event.get("type") == "result":
                        final = event
                    else:
                        await on_event(event)
                await process.wait()
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
        if final is None:
            raise ModelError("claude ended without a result", retryable=True)
        served = [m for m in final.get("modelUsage", {}) if m]
        if served:
            self.label = max(served, key=lambda m: final["modelUsage"][m].get("outputTokens", 0))
        return final

    @staticmethod
    def _usage(final: dict[str, Any]) -> Usage:
        raw = final.get("usage") or {}
        return Usage(
            turns=final.get("num_turns", 1),
            input_tokens=raw.get("input_tokens", 0) + raw.get("cache_creation_input_tokens", 0),
            output_tokens=raw.get("output_tokens", 0),
            cache_read_tokens=raw.get("cache_read_input_tokens", 0),
        )

    async def run_agent(self, task: AgentTask) -> AgentOutcome:
        await self._server.start()
        secret = self._server.register({t.name: t for t in task.tools})
        url = f"http://127.0.0.1:{self._server.port}/{secret}"
        config = json.dumps({"mcpServers": {_SERVER: {"type": "http", "url": url}}})
        allowed = [f"mcp__{_SERVER}__{t.name}" for t in task.tools]
        searching = task.max_searches > 0
        if searching:
            allowed.append("WebSearch")
        queries: dict[str, str] = {}
        searches = 0

        async def on_event(event: dict[str, Any]) -> None:
            nonlocal searches
            content = (event.get("message") or {}).get("content")
            if not isinstance(content, list):
                return
            for block in content:
                if block.get("type") == "tool_use" and block.get("name") == "WebSearch":
                    queries[block["id"]] = block.get("input", {}).get("query", "")
                    searches += 1
                elif block.get("type") == "tool_result" and block.get("tool_use_id") in queries:
                    hits = _hits(block.get("content"))
                    if task.on_search and hits:
                        await task.on_search(queries[block["tool_use_id"]], hits)

        command = self._command(
            task.system,
            task.effort,
            *("--mcp-config", config),
            *("--tools", "WebSearch" if searching else ""),
            *("--allowedTools", ",".join(allowed)),
            *("--max-turns", str(task.max_turns)),
        )
        try:
            final = await self._run(command, task.prompt, on_event)
        finally:
            self._server.release(secret)
        usage = self._usage(final)
        usage.searches = searches
        if final.get("subtype") == "error_max_turns":
            return AgentOutcome(usage, "turn_limit")
        if final.get("is_error"):
            raise _failure(final)
        return AgentOutcome(usage, "finished", str(final.get("result") or ""))

    async def generate[T: BaseModel](
        self, *, name: str, system: str, prompt: str, schema: type[T], effort: Effort = "medium"
    ) -> tuple[T, Usage]:
        async def ignore(_: dict[str, Any]) -> None:
            return None

        command = self._command(
            system,
            effort,
            *("--tools", ""),
            *("--json-schema", json.dumps(strict_schema(schema))),
        )
        final = await self._run(command, prompt, ignore)
        if final.get("is_error"):
            raise _failure(final)
        output = final.get("structured_output")
        if output is None:
            raise ModelError(f"{name}: no structured answer", retryable=True)
        try:
            return schema.model_validate(output), self._usage(final)
        except ValidationError as exc:
            raise ModelError(
                f"{name}: the answer did not match its schema", retryable=True
            ) from exc


def _failure(final: dict[str, Any]) -> ModelError:
    """Why the CLI gave up, in words that help. Its own text is not passed on: it can hold paths."""
    said = str(final.get("result") or "").lower()
    if "limit" in said and any(word in said for word in ("usage", "reset", "hit your", "reached")):
        # Trying again before the reset only fails again.
        return ModelError("the Claude Code usage limit was reached")
    if any(word in said for word in ("log in", "login", "authenticat", "credential")):
        return ModelError("Claude Code is not signed in")
    return ModelError("Claude Code stopped with an error", retryable=True)


def _hits(content: Any) -> list[SearchHit]:
    if isinstance(content, list):
        content = "\n".join(str(part.get("text", "")) for part in content)
    hits: list[SearchHit] = []
    for match in _LINKS.finditer(str(content) + "\n"):
        try:
            links = json.loads(match.group(1))
        except ValueError:
            continue
        hits += [SearchHit(str(i.get("title", "")), i["url"]) for i in links if i.get("url")]
    return hits
