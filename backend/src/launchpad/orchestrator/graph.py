"""A small DAG executor with retries, timeouts, checkpoints and partial failure.

It knows nothing about OAuth. Each node says what must have succeeded before it (`needs`) and what
only has to be over (`after`), which is what lets verification run on whatever research survived.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
from typing import Any, Protocol

import structlog

from ..db.tables import NodeStatus

log = structlog.get_logger(__name__)

TERMINAL = frozenset(
    {NodeStatus.SUCCEEDED, NodeStatus.FAILED, NodeStatus.SKIPPED, NodeStatus.CANCELLED}
)


@dataclass(frozen=True)
class NodeResult:
    output: dict[str, Any]
    usage: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Node[C]:
    key: str
    label: str
    run: Callable[[C], Awaitable[NodeResult]]
    needs: tuple[str, ...] = ()
    after: tuple[str, ...] = ()
    timeout: float = 60
    attempts: int = 1


class Journal(Protocol):
    """Told about every transition, so a run can be watched and resumed."""

    async def started(self, node: str, attempt: int) -> None: ...
    async def succeeded(self, node: str, result: NodeResult) -> None: ...
    async def retrying(self, node: str, attempt: int, error: str, delay: float) -> None: ...
    async def failed(self, node: str, error: str) -> None: ...
    async def skipped(self, node: str, because: str) -> None: ...
    async def cancelled(self, node: str) -> None: ...


def validate(nodes: Sequence[Node[Any]]) -> None:
    keys = {n.key for n in nodes}
    if len(keys) != len(nodes):
        raise ValueError("node keys must be unique")
    for node in nodes:
        unknown = {*node.needs, *node.after} - keys
        if unknown:
            raise ValueError(f"{node.key} depends on unknown nodes: {sorted(unknown)}")
    # Raises CycleError when the graph is not acyclic.
    TopologicalSorter({n.key: {*n.needs, *n.after} for n in nodes}).prepare()


def _describe(exc: BaseException) -> str:
    if isinstance(exc, TimeoutError):
        return "took too long"
    return str(exc) or type(exc).__name__


def _retryable(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or bool(getattr(exc, "retryable", False))


class Executor[C]:
    def __init__(
        self,
        nodes: Sequence[Node[C]],
        journal: Journal,
        *,
        backoff: Callable[[int], float] = lambda n: min(20.0, 2.0**n) * random.uniform(0.7, 1.3),  # noqa: S311
    ) -> None:
        validate(nodes)
        self._nodes = {n.key: n for n in nodes}
        self._journal = journal
        self._backoff = backoff

    async def run(
        self, context: C, completed: Mapping[str, dict[str, Any]] | None = None
    ) -> dict[str, NodeStatus]:
        """Run to the end. `completed` holds checkpointed outputs, whose nodes are not repeated."""
        status = {
            key: NodeStatus.SUCCEEDED if completed and key in completed else NodeStatus.PENDING
            for key in self._nodes
        }
        running: dict[asyncio.Task[NodeStatus], str] = {}
        try:
            while True:
                await self._skip_blocked(status)
                for key, node in self._nodes.items():
                    if status[key] is NodeStatus.PENDING and self._ready(node, status):
                        status[key] = NodeStatus.RUNNING
                        running[asyncio.create_task(self._attempt(node, context), name=key)] = key
                if not running:
                    return status
                done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    status[running.pop(task)] = task.result()
        except asyncio.CancelledError:
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)
            for key in running.values():
                await self._journal.cancelled(key)
            raise

    @staticmethod
    def _ready(node: Node[C], status: Mapping[str, NodeStatus]) -> bool:
        return all(status[n] is NodeStatus.SUCCEEDED for n in node.needs) and all(
            status[a] in TERMINAL for a in node.after
        )

    async def _skip_blocked(self, status: dict[str, NodeStatus]) -> None:
        """Skip nodes whose hard dependency did not succeed, following the chain downstream."""
        changed = True
        while changed:
            changed = False
            for key, node in self._nodes.items():
                if status[key] is not NodeStatus.PENDING:
                    continue
                blocker = next(
                    (
                        n
                        for n in node.needs
                        if status[n] in TERMINAL and status[n] is not NodeStatus.SUCCEEDED
                    ),
                    None,
                )
                if blocker is not None:
                    status[key] = NodeStatus.SKIPPED
                    await self._journal.skipped(key, blocker)
                    changed = True

    async def _attempt(self, node: Node[C], context: C) -> NodeStatus:
        for attempt in range(1, node.attempts + 1):
            await self._journal.started(node.key, attempt)
            try:
                async with asyncio.timeout(node.timeout):
                    result = await node.run(context)
            except Exception as exc:
                error = _describe(exc)
                if attempt < node.attempts and _retryable(exc):
                    delay = self._backoff(attempt)
                    await self._journal.retrying(node.key, attempt, error, delay)
                    await asyncio.sleep(delay)
                    continue
                log.warning("node.failed", node=node.key, error=error, exc_info=exc)
                await self._journal.failed(node.key, error)
                return NodeStatus.FAILED
            await self._journal.succeeded(node.key, result)
            return NodeStatus.SUCCEEDED
        raise AssertionError("unreachable")
