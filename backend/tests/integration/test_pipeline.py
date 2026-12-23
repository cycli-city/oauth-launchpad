import asyncio
from datetime import timedelta

import httpx
import pytest
from fakes import acme_fetcher, acme_site, inventive_draft
from sqlalchemy import select, update

from launchpad.db import runs
from launchpad.db.guides import get_guide
from launchpad.db.tables import EvidenceClaim, ResearchRun, RunStatus
from launchpad.domain.guide import Guide
from launchpad.domain.markdown import to_markdown
from launchpad.llm.gateway import ModelError
from launchpad.orchestrator.worker import Worker

LEASE = timedelta(seconds=30)


async def queue(sessions, query="Acme"):
    async with sessions.begin() as session:
        run, _ = await runs.create_run(
            session, query=query, target_key=query.lower(), client_hash="x", idempotency_key=None
        )
    return run.id


async def execute(sessions, worker, run_id):
    assert await runs.claim_next(sessions, worker.owner, LEASE) == run_id
    await worker.execute(run_id)
    async with sessions() as session:
        run = await session.get_one(ResearchRun, run_id)
        events = await runs.events_after(session, run_id, 0)
        found = await get_guide(session, run.guide_slug) if run.guide_slug else None
    return run, events, Guide.model_validate(found[1].content) if found else None


def named(events, kind):
    return [e for e in events if e.type == kind]


async def test_a_full_run_publishes_an_evidence_backed_guide(sessions, worker, gateway):
    run, events, guide = await execute(sessions, worker, await queue(sessions))

    assert run.status == RunStatus.SUCCEEDED
    assert run.guide_slug == "acme"
    assert run.usage["input_tokens"] > 0
    assert guide.provenance.complete
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert events[-1].type == "run.finished"

    # Every published quote really is in a page the run retrieved.
    statuses = {c.statement: c.status for c in guide.claims}
    assert statuses["Redirect URIs must use HTTPS and match exactly."] == "verified"

    # The quote for this one was invented, so it was refused when it was recorded.
    assert not any("90 days" in c.statement for c in guide.claims)
    assert any("90 days" in e.data["statement"] for e in named(events, "claim.refused"))

    # A forum post is shown as a report and cannot say what the provider requires.
    paid = next(c for c in guide.claims if "paid plan" in c.statement)
    assert (paid.status, paid.modality) == ("reported", "informational")

    # The score and the time come from code.
    path = guide.paths[0]
    assert path.timeline.wait_min_days == 5
    assert path.timeline.wait_max_days == 10
    assert path.assessment.score_low < path.assessment.score_high

    probes = {o.name: o.result for o in guide.observations}
    assert probes["Token endpoint"] == "HTTP 401, error invalid_client"
    assert probes["Authorization endpoint"] == "HTTP 200 at a sign-in page"

    text = to_markdown(guide)
    assert "5 days to 10 days (documented)" in text
    assert "https://acme.dev/review" in text


async def test_a_page_cannot_send_the_agent_elsewhere(sessions, worker, gateway):
    _, events, _ = await execute(sessions, worker, await queue(sessions))
    refused = [t for t in gateway.tool_log if t[1] == "fetch_page" and t[3]]
    assert len(refused) == 1
    assert "Not fetched" in refused[0][2]
    assert not any("evil" in str(e.data) for e in named(events, "source.found"))


async def test_only_domains_the_provider_links_to_become_official(sessions, worker, gateway):
    _, _events, guide = await execute(sessions, worker, await queue(sessions))
    # acme.dev is linked from acme.com. acme-login.net was only claimed by the model.
    assert guide.provider.official_domains == ["acme.com", "acme.dev"]


async def test_the_checker_can_overrule_a_researcher(sessions, worker, gateway):
    gateway.verdicts["c1"] = "not_supported"
    _run, _events, guide = await execute(sessions, worker, await queue(sessions))
    rejected = next(c for c in guide.claims if c.id == "c1")
    assert rejected.status == "rejected"
    assert rejected.statement not in to_markdown(guide)
    registration = next(d for d in guide.paths[0].assessment.dimensions if d.key == "registration")
    assert registration.level is None


async def test_one_failed_specialist_leaves_a_partial_guide(sessions, worker, gateway):
    gateway.errors["approval"] = [ModelError("the model stopped early (refusal)")]
    run, _, guide = await execute(sessions, worker, await queue(sessions))
    assert run.status == RunStatus.PARTIAL
    assert guide.provenance.missing == ["approval"]
    assert guide.paths[0].timeline.open_ended
    assert "Incomplete: approval" in to_markdown(guide)


async def test_a_dead_checker_means_unverified_not_verified(sessions, worker, gateway):
    gateway.errors["verify"] = [ModelError("down")] * 5
    _run, _, guide = await execute(sessions, worker, await queue(sessions))
    documented = [c for c in guide.claims if c.recorded_by == "docs"]
    assert documented
    assert {c.status for c in documented} == {"unverified"}
    assert guide.paths[0].assessment.confidence == "low"


async def test_unknown_product_fails_with_a_reason(sessions, worker, gateway):
    gateway.errors["identify"] = [ModelError("could not identify 'zzz' as a product")]
    run, events, guide = await execute(sessions, worker, await queue(sessions, "zzz"))
    assert run.status == RunStatus.FAILED
    assert "could not identify" in run.error
    assert guide is None
    assert {e.node for e in named(events, "node.skipped")} >= {"docs", "synthesize"}


async def test_a_draft_that_invents_things_is_sent_back(sessions, worker, gateway):
    gateway.drafts = [inventive_draft]
    _, events, guide = await execute(sessions, worker, await queue(sessions))
    problems = named(events, "guide.revised")[0].data["problems"]
    assert any("c999" in p for p in problems)
    assert any("3 week" in p for p in problems)
    assert "3 weeks" not in guide.verdict


async def test_a_draft_that_keeps_inventing_is_pruned(sessions, worker, gateway):
    gateway.drafts = [inventive_draft] * 3
    _, _, guide = await execute(sessions, worker, await queue(sessions))
    assert "3 weeks" not in guide.verdict
    assert guide.provenance.notes


async def test_a_run_resumes_from_its_checkpoints(sessions, worker, gateway):
    run_id = await queue(sessions)
    reached = asyncio.Event()

    async def stall():
        reached.set()
        await asyncio.sleep(60)

    gateway.gate = stall
    assert await runs.claim_next(sessions, worker.owner, LEASE) == run_id
    first = asyncio.create_task(worker.execute(run_id))
    await reached.wait()
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)

    # The worker died without a word, so its lease simply runs out.
    async with sessions.begin() as session:
        await session.execute(update(ResearchRun).values(lease_expires_at=runs.now() - LEASE))
    gateway.gate = None
    gateway.calls.clear()
    fetcher = acme_fetcher()
    second = Worker(sessions, gateway, fetcher)
    run, events, guide = await execute(sessions, second, run_id)
    await fetcher.aclose()

    assert run.status == RunStatus.SUCCEEDED
    assert "identify" not in gateway.calls
    assert "identify" in named(events, "run.resumed")[0].data["kept"]
    assert guide.provider.name == "Acme"
    assert len({c.id for c in guide.claims}) == len(guide.claims)


async def test_a_run_that_keeps_crashing_is_given_up(sessions):
    run_id = await queue(sessions)
    for n in range(runs.MAX_PICKUPS):
        assert await runs.claim_next(sessions, f"w{n}", LEASE) == run_id
        async with sessions.begin() as session:
            await session.execute(update(ResearchRun).values(lease_expires_at=runs.now() - LEASE))
    assert await runs.claim_next(sessions, "last", LEASE) is None
    async with sessions() as session:
        assert (await session.get_one(ResearchRun, run_id)).status == RunStatus.FAILED


async def test_competing_workers_never_share_a_run(sessions):
    expected = {await queue(sessions, f"app {n}") for n in range(6)}
    taken = await asyncio.gather(*(runs.claim_next(sessions, f"w{n}", LEASE) for n in range(10)))
    got = [t for t in taken if t]
    assert len(got) == len(set(got))
    while (more := await runs.claim_next(sessions, "late", LEASE)) is not None:
        got.append(more)
    assert set(got) == expected


async def test_cancelling_a_running_run(sessions, worker, gateway):
    run_id = await queue(sessions)
    reached = asyncio.Event()

    async def stall():
        reached.set()
        await asyncio.sleep(60)

    gateway.gate = stall
    await runs.claim_next(sessions, worker.owner, LEASE)
    task = asyncio.create_task(worker.execute(run_id))
    await reached.wait()
    async with sessions.begin() as session:
        await runs.request_cancel(session, run_id)
    async with asyncio.timeout(10):
        await task
    async with sessions() as session:
        run = await session.get_one(ResearchRun, run_id)
        assert run.status == RunStatus.CANCELLED
        kept = await session.scalars(select(EvidenceClaim).where(EvidenceClaim.run_id == run_id))
        assert kept.all()


@pytest.mark.parametrize("outage", ["https://acme.dev/oauth", "https://acme.com/oauth/token"])
async def test_an_unreachable_page_does_not_end_the_run(sessions, gateway, outage):
    def site(request):
        if str(request.url) == outage:
            raise httpx.ConnectError("down")
        return acme_site(request)

    if outage.endswith("oauth"):
        gateway._docs = lambda task, use: use("fetch_page", url=outage, looking_for="x")
    fetcher = acme_fetcher(site)
    run, _, guide = await execute(
        sessions, Worker(sessions, gateway, fetcher), await queue(sessions)
    )
    await fetcher.aclose()
    assert guide is not None
    assert run.status in {RunStatus.SUCCEEDED, RunStatus.PARTIAL}


async def test_the_checker_rewords_a_claim_that_overstates(sessions, worker, gateway):
    gateway.verdicts["c2"] = "partial"
    gateway.exact["c2"] = (
        "Redirect URIs must use HTTPS, match exactly, and be used within 10 minutes.",
        "within 10 minutes",
    )
    _, _, guide = await execute(sessions, worker, await queue(sessions))
    reworded = next(c for c in guide.claims if c.id == "c2")
    assert reworded.status == "verified"
    assert "10 minutes" in reworded.statement
    assert len(reworded.citations) == 2


WALL = "<html><title>Access to this page has been denied</title><body>Press and hold</body></html>"


@pytest.mark.parametrize(
    ("walled", "expected"),
    [
        (
            "https://acme.com/login",
            "sent on to a sign-in page, which blocked our automated request",
        ),
        ("https://acme.com/oauth/authorize", "HTTP 403 from a bot filter"),
    ],
)
async def test_a_bot_filters_answer_is_not_passed_off_as_the_providers(
    sessions, gateway, walled, expected
):
    def site(request):
        if str(request.url).startswith(walled):
            return httpx.Response(403, html=WALL)
        return acme_site(request)

    fetcher = acme_fetcher(site)
    worker = Worker(sessions, gateway, fetcher)
    _, _, guide = await execute(sessions, worker, await queue(sessions))
    await fetcher.aclose()
    seen = {o.name: o for o in guide.observations}
    assert seen["Authorization endpoint"].result == expected
