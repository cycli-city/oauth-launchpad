import asyncio
from dataclasses import replace
from graphlib import CycleError

import pytest

from launchpad.db.tables import NodeStatus
from launchpad.llm.gateway import ModelError
from launchpad.orchestrator.graph import Executor, Node, NodeResult, validate
from launchpad.orchestrator.pipeline import PIPELINE


class Recorder:
    def __init__(self):
        self.log = []

    async def started(self, node, attempt):
        self.log.append(("started", node, attempt))

    async def succeeded(self, node, result):
        self.log.append(("succeeded", node))

    async def retrying(self, node, attempt, error, delay):
        self.log.append(("retrying", node, error))

    async def failed(self, node, error):
        self.log.append(("failed", node, error))

    async def skipped(self, node, because):
        self.log.append(("skipped", node, because))

    async def cancelled(self, node):
        self.log.append(("cancelled", node))


def ok(key, log=None):
    async def run(ctx):
        if log is not None:
            log.append(key)
        return NodeResult({"key": key})

    return run


def fails(error):
    async def run(ctx):
        raise error

    return run


def execute(nodes, journal=None, completed=None):
    return Executor(nodes, journal or Recorder(), backoff=lambda n: 0).run(None, completed)


def test_the_real_pipeline_is_a_valid_graph():
    validate(PIPELINE)


async def test_probe_waits_for_discovery_even_when_the_docs_are_already_done():
    order = []

    def stage(key):
        async def run(ctx):
            order.append(f"{key} in")
            await asyncio.sleep(0)
            order.append(f"{key} out")
            return NodeResult({})

        return run

    nodes = [replace(n, run=stage(n.key)) for n in PIPELINE]
    await execute(nodes, completed={"identify": {}, "docs": {}, "approval": {}})
    assert order[:4] == ["discover in", "discover out", "probe in", "probe out"]


def test_cycles_and_unknown_dependencies_are_refused():
    with pytest.raises(CycleError):
        validate([Node("a", "", ok("a"), needs=("b",)), Node("b", "", ok("b"), after=("a",))])
    with pytest.raises(ValueError, match="unknown"):
        validate([Node("a", "", ok("a"), needs=("zzz",))])


async def test_independent_nodes_run_at_the_same_time():
    barrier = asyncio.Barrier(2)

    async def meet(ctx):
        # Hangs unless both nodes are running at once.
        async with asyncio.timeout(1):
            await barrier.wait()
        return NodeResult({})

    status = await execute([Node("a", "", meet), Node("b", "", meet)])
    assert set(status.values()) == {NodeStatus.SUCCEEDED}


async def test_soft_dependents_run_after_a_failure_and_hard_ones_are_skipped():
    journal = Recorder()
    status = await execute(
        [
            Node("a", "", fails(ValueError("boom"))),
            Node("hard", "", ok("hard"), needs=("a",)),
            Node("harder", "", ok("harder"), needs=("hard",)),
            Node("soft", "", ok("soft"), after=("a",)),
        ],
        journal,
    )
    assert status == {
        "a": NodeStatus.FAILED,
        "hard": NodeStatus.SKIPPED,
        "harder": NodeStatus.SKIPPED,
        "soft": NodeStatus.SUCCEEDED,
    }
    assert ("failed", "a", "boom") in journal.log


async def test_only_retryable_errors_are_retried():
    calls = []

    async def flaky(ctx):
        calls.append(1)
        if len(calls) == 1:
            raise ModelError("busy", retryable=True)
        return NodeResult({})

    status = await execute(
        [
            Node("flaky", "", flaky, attempts=3),
            Node("broken", "", fails(ModelError("bad key")), attempts=3),
        ],
        journal := Recorder(),
    )
    assert status == {"flaky": NodeStatus.SUCCEEDED, "broken": NodeStatus.FAILED}
    assert len(calls) == 2
    assert [e for e in journal.log if e[:2] == ("started", "broken")] == [("started", "broken", 1)]


async def test_timeout_is_reported_in_plain_words():
    async def slow(ctx):
        await asyncio.sleep(5)

    journal = Recorder()
    await execute([Node("slow", "", slow, timeout=0.01)], journal)
    assert ("failed", "slow", "took too long") in journal.log


async def test_checkpointed_nodes_are_not_repeated():
    ran = []
    status = await execute(
        [Node("a", "", ok("a", ran)), Node("b", "", ok("b", ran), needs=("a",))],
        completed={"a": {}},
    )
    assert ran == ["b"]
    assert status["a"] is NodeStatus.SUCCEEDED


async def test_cancelling_stops_running_nodes():
    started = asyncio.Event()

    async def forever(ctx):
        started.set()
        await asyncio.sleep(60)

    journal = Recorder()
    task = asyncio.create_task(execute([Node("a", "", forever)], journal))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ("cancelled", "a") in journal.log
