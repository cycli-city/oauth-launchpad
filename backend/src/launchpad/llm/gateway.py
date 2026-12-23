"""What the research agents need from a model, independent of who runs it.

Two implementations exist: `anthropic_gateway` for deployments and `claude_code_gateway` for running
locally with a signed-in Claude Code. The agents, tools and checks are identical under both.
"""

from __future__ import annotations

import copy
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ValidationError

Effort = Literal["low", "medium", "high"]


class ModelError(Exception):
    """The model could not produce a usable answer. `retryable` guides the orchestrator."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class ToolRefusal(Exception):
    """Raised by a tool handler to tell the agent what it did wrong, so it can correct itself."""


@dataclass
class Usage:
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    searches: int = 0

    def add(self, other: Usage) -> None:
        for name in self.__dataclass_fields__:
            setattr(self, name, getattr(self, name) + getattr(other, name))

    def as_dict(self) -> dict[str, int]:
        return {name: getattr(self, name) for name in self.__dataclass_fields__}


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[Any], Awaitable[str]]

    async def call(self, raw: object) -> tuple[str, bool]:
        """Validate, run, and return (text, is_error). Never raises for the agent's mistakes."""
        try:
            parsed = self.input_model.model_validate(raw)
        except ValidationError as exc:
            issues = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()[:6]
            )
            return f"Invalid input. {issues}", True
        try:
            return await self.handler(parsed), False
        except ToolRefusal as exc:
            return str(exc), True


SearchCallback = Callable[[str, Sequence[SearchHit]], Awaitable[None]]


@dataclass(frozen=True)
class AgentTask:
    name: str
    system: str
    prompt: str
    tools: Sequence[Tool]
    max_turns: int
    max_searches: int = 0
    effort: Effort = "medium"
    on_search: SearchCallback | None = None
    # Lets the caller end the loop as soon as the agent has handed in its work.
    is_done: Callable[[], bool] = field(default=lambda: False)


@dataclass
class AgentOutcome:
    usage: Usage
    # finished | turn_limit
    ended: str
    final_text: str = ""


class ModelGateway(Protocol):
    label: str

    async def run_agent(self, task: AgentTask) -> AgentOutcome: ...

    async def generate[T: BaseModel](
        self, *, name: str, system: str, prompt: str, schema: type[T], effort: Effort = "medium"
    ) -> tuple[T, Usage]: ...

    async def read(self, url: str) -> tuple[str, str] | None: ...

    async def aclose(self) -> None: ...


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema in the subset structured outputs accept: closed objects, nothing optional."""
    schema = copy.deepcopy(model.model_json_schema())

    def visit(node: Any, *, named: bool = False) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            if not named:
                for key in ("title", "default", "minLength", "maxLength", "minItems", "maxItems"):
                    node.pop(key, None)
                if node.get("type") == "object":
                    node["additionalProperties"] = False
                    node["required"] = list(node.get("properties", {}))
            for key, value in node.items():
                # Keys under `properties` and `$defs` are names, not schema keywords.
                visit(value, named=key in {"properties", "$defs"})

    visit(schema)
    return schema
