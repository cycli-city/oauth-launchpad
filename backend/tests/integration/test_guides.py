import json

import pytest
from fakes import acme_fetcher
from sqlalchemy import text
from test_pipeline import execute, queue

from launchpad.db import runs
from launchpad.db.guides import get_guide, publish
from launchpad.domain.guide import Origin
from launchpad.library.bundle import DATA, Bundle, load_library
from launchpad.library.recorded import RecordedRun, load_recorded, record, replay
from launchpad.library.verify import probe_again


async def published(sessions, guide):
    async with sessions.begin() as session:
        return await publish(session, guide)


def as_curated(guide):
    provenance = guide.provenance.model_copy(update={"origin": Origin.CURATED})
    return guide.model_copy(update={"provenance": provenance})


async def test_a_reviewed_guide_takes_over_the_link_and_a_live_one_never_does(
    sessions, worker, gateway
):
    _, _, live = await execute(sessions, worker, await queue(sessions))
    reviewed = as_curated(live)
    assert await published(sessions, reviewed) == "acme"
    again = live.model_copy(update={"verdict": "Something newer."})
    assert await published(sessions, again) == "acme-live"
    async with sessions() as session:
        row, version = await get_guide(session, "acme")
        assert (row.origin, version.version) == ("curated", 2)
        # The version someone was sent earlier is still there.
        assert (await get_guide(session, "acme", 1))[1].content["provenance"]["origin"] == (
            "generated"
        )


async def test_publishing_the_same_guide_twice_adds_no_version(sessions, worker, gateway):
    _, _, guide = await execute(sessions, worker, await queue(sessions))
    curated = as_curated(guide)
    await published(sessions, curated)
    await published(sessions, curated)
    async with sessions() as session:
        assert (await get_guide(session, "acme"))[0].current_version == 2


async def test_products_on_one_domain_are_separate_providers(sessions, worker, gateway):
    _, _, guide = await execute(sessions, worker, await queue(sessions))
    other = guide.model_copy(
        update={
            "provider": guide.provider.model_copy(
                update={"name": "Acme Calendar", "slug": "acme-calendar"}
            )
        }
    )
    assert await published(sessions, other) == "acme-calendar"
    async with sessions() as session:
        first = await get_guide(session, "acme")
        assert first[0].card["name"] == "Acme"


def test_a_bundle_holds_nothing_that_is_computed():
    for path in DATA.glob("*.json"):
        body = path.read_text()
        for computed in ('"score_low"', '"timeline"', '"effort"', '"actor"'):
            assert computed not in body, f"{path.name} stores {computed}"
        assert Bundle.model_validate(json.loads(body)).review is not None


@pytest.mark.parametrize("name", sorted(load_library()))
def test_every_curated_guide_passes_the_same_rules_as_a_generated_one(name):
    guide = load_library()[name].to_guide()
    assert guide.provenance.origin is Origin.CURATED
    default = guide.path(guide.default_path)
    assert default.steps
    assert all(c.citations for c in guide.claims if c.usable)


async def test_probing_again_replaces_observations_and_leaves_the_text_alone(
    sessions, worker, gateway
):
    _, _, guide = await execute(sessions, worker, await queue(sessions))
    bundle = Bundle.from_guide(guide)
    bundle.observations = []
    fetcher = acme_fetcher()
    again = await probe_again(bundle, fetcher)
    await fetcher.aclose()
    assert {o.name for o in again.observations} == {"Authorization endpoint", "Token endpoint"}
    assert again.claims == bundle.claims
    assert again.draft == bundle.draft
    again.to_guide()


async def test_a_recorded_run_plays_back_exactly_as_it_happened(sessions, worker, gateway):
    run, events, guide = await execute(sessions, worker, await queue(sessions))
    async with sessions() as session:
        saved = RecordedRun.model_validate_json((await record(session, run.id)).model_dump_json())
        await session.execute(text("truncate research_runs, guides, providers cascade"))
        await session.commit()
    for expected in (True, False):
        async with sessions.begin() as session:
            assert await replay(session, saved) is expected
    async with sessions() as session:
        played = await runs.events_after(session, run.id, 0)
        assert [(e.seq, e.type, e.data) for e in played] == [
            (e.seq, e.type, e.data) for e in events
        ]
        row, version = await get_guide(session, "acme")
        assert (row.origin, version.version, version.run_id) == ("generated", 1, run.id)
        assert version.content["verdict"] == guide.verdict


@pytest.mark.parametrize("saved", load_recorded(), ids=lambda r: r.query)
def test_recordings_in_the_library_are_real_and_complete(saved):
    assert saved.events[0].type == "run.started"
    assert saved.events[-1].type == "run.finished"
    assert saved.guide.provenance.origin is Origin.GENERATED
    assert saved.guide.provenance.run_id == str(saved.id)
    assert {c.id for c in saved.guide.claims} == {c.id for c in saved.claims}
