"""Takes runs from the queue and drives each one through the pipeline."""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import func, select, update

from ..agents.workspace import Workspace
from ..db import runs as store
from ..db.session import SessionFactory
from ..db.tables import NodeStatus, ResearchEvent, ResearchRun, RunStatus
from ..llm.gateway import ModelGateway
from ..net.fetcher import Fetcher
from .graph import Executor, NodeResult
from .pipeline import LABELS, PIPELINE, RunContext

log = structlog.get_logger(__name__)

IDLE_POLL_SECONDS = 1.0


class EventLog:
    """Appends to a run's event stream. One worker holds the run, so a local counter is enough."""

    def __init__(self, sessions: SessionFactory, run_id: uuid.UUID) -> None:
        self._sessions = sessions
        self._run_id = run_id
        self._seq = 0
        self._lock = asyncio.Lock()

    async def open(self) -> None:
        async with self._sessions() as session:
            latest = await session.scalar(
                select(func.max(ResearchEvent.seq)).where(ResearchEvent.run_id == self._run_id)
            )
        self._seq = latest or 0

    async def write(self, kind: str, data: dict[str, Any], node: str | None = None) -> None:
        async with self._lock:
            async with self._sessions.begin() as session:
                session.add(
                    ResearchEvent(
                        run_id=self._run_id, seq=self._seq + 1, type=kind, node=node, data=data
                    )
                )
            self._seq += 1


class DbJournal:
    def __init__(self, context: RunContext, events: EventLog) -> None:
        self._context = context
        self._events = events

    async def _save(self, node: str, **values: Any) -> None:
        async with self._context.sessions.begin() as session:
            await store.save_node(session, self._context.run_id, node, **values)

    async def started(self, node: str, attempt: int) -> None:
        await self._save(
            node, status=NodeStatus.RUNNING, attempts=attempt, started_at=store.now(), error=None
        )
        await self._events.write("node.started", {"label": LABELS[node], "attempt": attempt}, node)

    async def succeeded(self, node: str, result: NodeResult) -> None:
        self._context.outputs[node] = result.output
        await self._save(
            node,
            status=NodeStatus.SUCCEEDED,
            output=result.output,
            usage=result.usage,
            finished_at=store.now(),
        )
        if node == "identify":
            async with self._context.sessions.begin() as session:
                await session.execute(
                    update(ResearchRun)
                    .where(ResearchRun.id == self._context.run_id)
                    .values(profile=result.output["profile"])
                )
        summary = result.output.get("summary")
        data = {"summary": summary} if isinstance(summary, str) else {}
        await self._events.write("node.succeeded", data, node)

    async def retrying(self, node: str, attempt: int, error: str, delay: float) -> None:
        await self._events.write(
            "node.retrying", {"attempt": attempt, "error": error, "delay": round(delay, 1)}, node
        )

    async def failed(self, node: str, error: str) -> None:
        self._context.failed.append(node)
        await self._save(node, status=NodeStatus.FAILED, error=error, finished_at=store.now())
        await self._events.write("node.failed", {"error": error}, node)

    async def skipped(self, node: str, because: str) -> None:
        self._context.failed.append(node)
        await self._save(node, status=NodeStatus.SKIPPED, error=f"{because} did not finish")
        await self._events.write("node.skipped", {"because": because}, node)

    async def cancelled(self, node: str) -> None:
        await self._save(node, status=NodeStatus.CANCELLED, finished_at=store.now())


class Worker:
    def __init__(
        self,
        sessions: SessionFactory,
        gateway: ModelGateway,
        fetcher: Fetcher,
        *,
        concurrency: int = 2,
        lease_seconds: int = 60,
        probes_enabled: bool = True,
    ) -> None:
        self._sessions = sessions
        self._gateway = gateway
        self._fetcher = fetcher
        self._lease = timedelta(seconds=lease_seconds)
        self._probes = probes_enabled
        self._slots = asyncio.Semaphore(concurrency)
        self._tasks: set[asyncio.Task[None]] = set()
        self.owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"

    async def run_forever(self) -> None:
        log.info("worker.started", owner=self.owner, model=self._gateway.label)
        try:
            while True:
                await self._slots.acquire()
                try:
                    run_id = await store.claim_next(self._sessions, self.owner, self._lease)
                except Exception:
                    # A database blip must not end the worker.
                    log.exception("worker.claim_failed")
                    run_id = None
                if run_id is None:
                    self._slots.release()
                    await asyncio.sleep(IDLE_POLL_SECONDS)
                    continue
                task = asyncio.create_task(self._guarded(run_id))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        finally:
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _guarded(self, run_id: uuid.UUID) -> None:
        try:
            await self.execute(run_id)
        except asyncio.CancelledError:
            await asyncio.shield(store.release(self._sessions, run_id, self.owner))
            raise
        except Exception:
            # The lease expires and another attempt picks the run up from its checkpoints.
            log.exception("run.crashed", run_id=str(run_id))
        finally:
            self._slots.release()

    async def execute(self, run_id: uuid.UUID) -> None:
        structlog.contextvars.bind_contextvars(run_id=str(run_id))
        context, events, completed = await self._prepare(run_id)
        executor = Executor(PIPELINE, DbJournal(context, events))
        work = asyncio.create_task(executor.run(context, completed))
        watcher = asyncio.create_task(self._keep_lease(run_id, work))
        try:
            await work
        except asyncio.CancelledError:
            if not watcher.done() or watcher.result() == "lost":
                # Shutting down, or another worker owns this run now. Either way, not ours to end.
                raise
            async with self._sessions.begin() as session:
                await store.finish_run(session, run_id, self.owner, RunStatus.CANCELLED)
            await events.write("run.finished", {"status": RunStatus.CANCELLED})
            return
        finally:
            work.cancel()
            watcher.cancel()
            await asyncio.gather(work, watcher, return_exceptions=True)
        await self._finish(context, events)

    async def _prepare(
        self, run_id: uuid.UUID
    ) -> tuple[RunContext, EventLog, dict[str, dict[str, Any]]]:
        events = EventLog(self._sessions, run_id)
        await events.open()
        run_store = store.RunStore(self._sessions, run_id)
        sources, texts, claims = await run_store.load()
        async with self._sessions() as session:
            run = await session.get_one(ResearchRun, run_id)
            nodes = await store.get_nodes(session, run_id)
            query, pickups = run.query, run.pickups
        completed = {n.node: n.output or {} for n in nodes if n.status == NodeStatus.SUCCEEDED}
        workspace = Workspace(
            query=query,
            fetcher=self._fetcher,
            emit=events.write,
            store=run_store,
            sources=sources,
            texts=texts,
            claims=claims,
        )
        context = RunContext(
            run_id=run_id,
            ws=workspace,
            gateway=self._gateway,
            sessions=self._sessions,
            probes_enabled=self._probes,
            outputs=dict(completed),
        )
        context.restore()
        if pickups > 1:
            await events.write("run.resumed", {"kept": sorted(completed)})
        else:
            await events.write("run.started", {"query": query})
        return context, events, completed

    async def _keep_lease(self, run_id: uuid.UUID, work: asyncio.Task[Any]) -> str:
        """Renew the lease while the work runs. Stops the work if it is cancelled or taken over."""
        interval = self._lease.total_seconds() / 3
        waited = 0.0
        while True:
            await asyncio.sleep(1)
            waited += 1
            if waited < min(interval, 3):
                continue
            waited = 0
            try:
                ours, cancel = await store.heartbeat(
                    self._sessions, run_id, self.owner, self._lease
                )
            except Exception:
                log.exception("run.heartbeat_failed")
                continue
            if not ours or cancel:
                work.cancel()
                return "cancelled" if ours else "lost"

    async def _finish(self, context: RunContext, events: EventLog) -> None:
        slug = context.outputs.get("synthesize", {}).get("slug")
        if slug is None:
            status = RunStatus.FAILED
        else:
            status = RunStatus.PARTIAL if context.failed else RunStatus.SUCCEEDED
        async with self._sessions.begin() as session:
            nodes = await store.get_nodes(session, context.run_id)
            usage: dict[str, int] = {}
            for node in nodes:
                for key, value in (node.usage or {}).items():
                    usage[key] = usage.get(key, 0) + value
            failed = next((n for n in nodes if n.status == NodeStatus.FAILED), None)
            error = failed.error if failed and slug is None else None
            await store.finish_run(
                session,
                context.run_id,
                self.owner,
                status,
                guide_slug=slug,
                usage=usage,
                model=self._gateway.label,
                error=error,
            )
        await events.write("run.finished", {"status": status, "slug": slug, "error": error})
        log.info("run.finished", status=status, slug=slug, usage=usage)
