import asyncio
import json

import pytest

from launchpad.api.app import client_address, target_key
from launchpad.db import runs
from launchpad.llm.gateway import ModelError
from launchpad.runtime import Runtime


async def work_one(sessions, worker):
    from datetime import timedelta

    run_id = await runs.claim_next(sessions, worker.owner, timedelta(seconds=30))
    await worker.execute(run_id)


async def start(api, query="Acme", **headers):
    return await api.post("/api/runs", json={"query": query}, headers=headers)


async def test_submit_watch_and_share(api, sessions, worker):
    started = await start(api)
    assert started.status_code == 202
    run_id = started.json()["run_id"]
    await work_one(sessions, worker)

    run = (await api.get(f"/api/runs/{run_id}")).json()
    assert run["status"] == "succeeded"
    assert {n["status"] for n in run["nodes"]} == {"succeeded"}

    slug = run["guide_slug"]
    first, second = await asyncio.gather(
        api.get(f"/api/guides/{slug}"), api.get(f"/api/guides/{slug}")
    )
    assert first.status_code == 200
    assert first.json() == second.json()
    markdown = await api.get(f"/api/guides/{slug}.md")
    assert markdown.headers["content-type"].startswith("text/markdown")
    assert markdown.text.startswith("# Acme: OAuth setup and approval")

    listed = (await api.get("/api/guides")).json()["guides"]
    assert [g["slug"] for g in listed] == [slug]

    evidence = (await api.get(f"/api/runs/{run_id}/evidence")).json()
    ids = {s["id"] for s in evidence["sources"]}
    assert all(c["source_id"] in ids for claim in evidence["claims"] for c in claim["citations"])

    # The next person to ask gets the finished guide instead of a new run.
    for query in ("acme", "https://www.acme.com/pricing"):
        assert (await start(api, query)).json() == {
            "kind": "existing",
            "slug": slug,
            "run_id": None,
            "joined": False,
        }


async def test_event_stream_replays_and_resumes(api, sessions, worker):
    run_id = (await start(api)).json()["run_id"]
    await work_one(sessions, worker)

    def parse(body):
        blocks = [b for b in body.split("\n\n") if b.startswith("id: ")]
        return [json.loads(b.split("data: ", 1)[1]) for b in blocks]

    full = await api.get(f"/api/runs/{run_id}/events")
    events = parse(full.text)
    assert events[0]["type"] == "run.started"
    assert events[-1]["type"] == "run.finished"
    assert full.text.endswith("event: end\ndata: {}\n\n")

    rest = await api.get(f"/api/runs/{run_id}/events", headers={"Last-Event-ID": "5"})
    assert parse(rest.text) == events[5:]


async def test_second_request_joins_the_run_in_progress(api):
    first = (await start(api, "Acme")).json()
    second = (await start(api, "  ACME ")).json()
    assert second["run_id"] == first["run_id"]
    assert second["joined"] is True


async def test_simultaneous_requests_create_one_run(api):
    answers = await asyncio.gather(*(start(api, "Acme") for _ in range(3)))
    assert {a.status_code for a in answers} == {202}
    assert len({a.json()["run_id"] for a in answers}) == 1


async def test_idempotency_key(api):
    first = await start(api, "Acme", **{"Idempotency-Key": "k1"})
    again = await start(api, "Acme", **{"Idempotency-Key": "k1"})
    assert first.json()["run_id"] == again.json()["run_id"]


async def test_hourly_limit_per_client(api):
    for n in range(3):
        assert (await start(api, f"app {n}")).status_code == 202
    limited = await start(api, "one too many")
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "3600"
    assert limited.headers["content-type"] == "application/problem+json"
    # Joining a run that already exists costs nothing, so it still works.
    assert (await start(api, "app 0")).status_code == 202


@pytest.mark.parametrize(
    ("query", "status"),
    [
        ("", 422),
        ("!!", 422),
        ("x" * 300, 422),
        ("http://169.254.169.254/latest", 422),
        ("file:///etc/passwd", 422),
    ],
)
async def test_bad_input_is_refused(api, query, status):
    response = await start(api, query)
    assert response.status_code == status
    assert response.json()["detail"]


async def test_not_found_is_a_problem_document(api, unknown_id):
    for path in ("/api/guides/nope", f"/api/runs/{unknown_id}", f"/api/runs/{unknown_id}/events"):
        response = await api.get(path)
        assert response.status_code == 404
        assert response.json()["type"].startswith("urn:launchpad:")


async def test_cancel_before_it_starts(api):
    run_id = (await start(api)).json()["run_id"]
    assert (await api.post(f"/api/runs/{run_id}/cancel")).json()["status"] == "cancelled"


async def test_without_a_model_the_library_still_works(api):
    old = api.app.state.runtime
    api.app.state.runtime = Runtime(None, "No key is configured.", old.fetcher, None)
    refused = await start(api)
    assert refused.status_code == 503
    assert refused.json()["detail"] == "No key is configured."
    assert (await api.get("/api/guides")).status_code == 200
    assert (await api.get("/api/meta")).json()["live_research"] is False


def test_forwarded_addresses_are_believed_only_up_to_our_own_proxies():
    class Fake:
        headers = {"x-forwarded-for": "1.1.1.1, 2.2.2.2, 3.3.3.3"}  # noqa: RUF012
        client = type("C", (), {"host": "10.0.0.1"})

    assert client_address(Fake, 0) == "10.0.0.1"
    assert client_address(Fake, 1) == "3.3.3.3"
    assert client_address(Fake, 2) == "2.2.2.2"


def test_target_key_treats_a_site_and_its_pages_alike():
    assert target_key("https://www.Acme.com/pricing?x=1") == target_key("acme.com")
    assert target_key("  Acme   CRM ") == "acme crm"


async def test_a_stopped_run_continues_without_repeating_finished_work(
    api, sessions, worker, gateway
):
    gateway.errors["synthesize"] = [ModelError("the usage limit was reached")]
    gateway.errors["verify"] = [ModelError("the usage limit was reached")]
    run_id = (await start(api)).json()["run_id"]
    await work_one(sessions, worker)
    stopped = (await api.get(f"/api/runs/{run_id}")).json()
    assert stopped["status"] == "failed"
    assert stopped["error"] == "the usage limit was reached"

    gateway.calls.clear()
    assert (await api.post(f"/api/runs/{run_id}/resume")).json()["status"] == "queued"
    await work_one(sessions, worker)
    # The unread claims are read now; nothing is researched again.
    assert gateway.calls == ["verify", "synthesize"]
    run = (await api.get(f"/api/runs/{run_id}")).json()
    assert run["status"] == "succeeded"
    guide = (await api.get(f"/api/guides/{run['guide_slug']}")).json()["guide"]
    assert guide["provenance"]["summary"]["unverified"] == 0
    assert (await api.post(f"/api/runs/{run_id}/resume")).status_code == 409


async def test_claims_already_read_are_not_read_again(api, sessions, worker, gateway):
    gateway.errors["synthesize"] = [ModelError("stopped")]
    run_id = (await start(api)).json()["run_id"]
    await work_one(sessions, worker)
    gateway.calls.clear()
    await api.post(f"/api/runs/{run_id}/resume")
    await work_one(sessions, worker)
    assert gateway.calls == ["synthesize"]
