"""Command line: run the service, manage the library, research from a terminal."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import ProgrammingError

from .api.app import target_key
from .config import get_settings
from .db import runs
from .db.guides import get_guide, publish
from .db.session import make_engine, make_sessions
from .db.tables import ResearchRun
from .domain.assemble import GuideProblem
from .domain.guide import Guide
from .library.bundle import DATA, Bundle, ReviewRecord, load_library
from .library.recorded import RECORDED, load_recorded, record, replay
from .library.review import clone_for_review, load_review, prepare
from .library.verify import Recheck, probe_again, recheck, rejudge, report
from .logs import configure_logging
from .runtime import Runtime, make_fetcher, make_gateway

REPORT = Path(__file__).parents[3] / "docs" / "verification-report.md"


def _describe(event: Any) -> str | None:
    data = event.data
    match event.type:
        case "node.started":
            return f"\n== {data['label']}" + (
                f" (try {data['attempt']})" if data["attempt"] > 1 else ""
            )
        case "search.done":
            return f"  search   {data['query']} ({len(data['results'])} results)"
        case "source.found":
            return f"  read     [{data['id']} tier {data['tier']}] {data['url']}"
        case "source.failed":
            return f"  unread   {data['url']}: {data['reason']}"
        case "claim.recorded":
            return f"  claim    [{data['id']}] {data['statement']}"
        case "claim.refused":
            return f"  refused  {data['statement']}\n           {data['reason']}"
        case "claim.checked" if data["status"] not in {"verified", "observed"}:
            head = f"  {data['status']:<9}[{data['id']}] {data['statement']}"
            return f"{head}\n           {data['reason']}"
        case "gap.noted":
            return f"  gap      {data['question']}"
        case "probe.done":
            return f"  tried    {data['name']}: {data['result']}"
        case "guide.revised":
            return "  redraft  " + "; ".join(data["problems"][:3])
        case "node.failed" | "node.retrying":
            return f"  {event.type.split('.')[1]:<9}{data['error']}"
        case "run.finished":
            return f"\nFinished: {data['status']}" + (
                f", {data['error']}" if data.get("error") else ""
            )
        case _:
            return None


async def research(query: str) -> int:
    """Queue a run, work on it here, and print its events as they are stored."""
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessions = make_sessions(engine)
    runtime = await Runtime.create(settings, sessions)
    if runtime.worker is None:
        print(runtime.reason, file=sys.stderr)
        return 1
    try:
        async with sessions.begin() as session:
            run, _ = await runs.create_run(
                session,
                query=query,
                target_key=target_key(query),
                client_hash="cli",
                idempotency_key=None,
            )
        # Claimed directly, so a queue with other runs in it does not matter.
        async with sessions.begin() as session:
            row = await session.get_one(ResearchRun, run.id, with_for_update=True)
            row.status, row.lease_owner = "running", runtime.worker.owner
            row.pickups += 1
            row.started_at = runs.now()
            row.lease_expires_at = runs.now() + timedelta(seconds=settings.lease_seconds)
        work = asyncio.create_task(runtime.worker.execute(run.id))
        seq = 0
        while True:
            finished = work.done()
            async with sessions() as session:
                for event in await runs.events_after(session, run.id, seq):
                    seq = event.seq
                    if line := _describe(event):
                        print(line, flush=True)
            if finished:
                break
            await asyncio.sleep(0.5)
        await work
        async with sessions() as session:
            row = await session.get_one(ResearchRun, run.id)
            print(json.dumps({"slug": row.guide_slug, "usage": row.usage, "model": row.model}))
            return 0 if row.guide_slug else 1
    finally:
        await runtime.aclose()
        await engine.dispose()


async def review(slug: str, resume: uuid.UUID | None = None) -> int:
    """Apply `library/reviews/<slug>.json` to a guide's research, then verify and write it again.

    `resume` continues a review that was interrupted, keeping the claims it had already checked.
    """
    settings = get_settings()
    notes = load_review(slug)
    engine = make_engine(settings.database_url)
    sessions = make_sessions(engine)
    runtime = await Runtime.create(settings, sessions)
    try:
        if runtime.worker is None:
            print(runtime.reason, file=sys.stderr)
            return 1
        if resume is None:
            async with sessions() as session:
                found = await get_guide(session, slug)
            if found is None or found[1].run_id is None:
                print(f"no researched guide called {slug}", file=sys.stderr)
                return 1
            run_id = await clone_for_review(
                sessions, found[1].run_id, notes, owner=runtime.worker.owner
            )
            for problem in await prepare(sessions, runtime.fetcher, run_id, notes):
                print("  refused ", problem)
        else:
            run_id = resume
            async with sessions.begin() as session:
                row = await runs.resume_run(session, run_id)
                if row is None or row.status != "queued":
                    print("that run is not stopped", file=sys.stderr)
                    return 1
                row.status, row.lease_owner = "running", runtime.worker.owner
                row.lease_expires_at = runs.now() + runs.REVIEW_LEASE
                row.pickups += 1
        await runtime.worker.execute(run_id)
        async with sessions() as session:
            row = await session.get_one(ResearchRun, run_id)
            if row.guide_slug is None:
                print(row.error, file=sys.stderr)
                return 1
            found = await get_guide(session, row.guide_slug)
        assert found is not None
        guide = Guide.model_validate(found[1].content)
        bundle = Bundle.from_guide(guide)
        bundle.review = ReviewRecord(on=notes.on, corrections=notes.corrections)
        bundle.write(DATA / f"{slug}.json")
        print(DATA / f"{slug}.json", guide.provenance.summary)
        return 0
    finally:
        await runtime.aclose()
        await engine.dispose()


async def seed() -> int:
    """Publish the curated library. Safe to repeat: unchanged guides are left alone."""
    engine = make_engine(get_settings().database_url)
    sessions = make_sessions(engine)
    failed = 0
    try:
        for name, bundle in load_library().items():
            try:
                guide = bundle.to_guide()
            except GuideProblem as exc:
                failed += 1
                print(f"{name}: not published\n  " + "\n  ".join(exc.problems), file=sys.stderr)
                continue
            async with sessions.begin() as session:
                print("published", await publish(session, guide))
        for recorded in load_recorded():
            async with sessions.begin() as session:
                if await replay(session, recorded):
                    print("replayed", recorded.query)
    finally:
        await engine.dispose()
    return 1 if failed else 0


async def record_run(run_id: uuid.UUID) -> int:
    """Save a finished run to the library folder, to be shown where live research is off."""
    engine = make_engine(get_settings().database_url)
    try:
        async with make_sessions(engine)() as session:
            recorded = await record(session, run_id)
    finally:
        await engine.dispose()
    RECORDED.mkdir(exist_ok=True)
    path = RECORDED / f"{recorded.guide.provider.slug}.json"
    body = recorded.model_dump(mode="json")
    path.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n")
    print(path)
    return 0


async def export(slug: str) -> int:
    """Copy a generated guide into the library folder, ready to be reviewed."""
    engine = make_engine(get_settings().database_url)
    try:
        async with make_sessions(engine)() as session:
            found = await get_guide(session, slug)
    finally:
        await engine.dispose()
    if found is None:
        print(f"no guide called {slug}", file=sys.stderr)
        return 1
    guide = Guide.model_validate(found[1].content)
    path = DATA / f"{guide.provider.slug}.json"
    Bundle.from_guide(guide).write(path)
    print(path)
    return 0


async def probe_guide(name: str) -> int:
    """Run the endpoint checks for a curated guide from this machine's network."""
    fetcher = make_fetcher(get_settings(), None)
    try:
        bundle = await probe_again(load_library()[name], fetcher)
    except KeyError:
        print(f"no curated guide called {name}", file=sys.stderr)
        return 1
    finally:
        await fetcher.aclose()
    for seen in bundle.observations:
        print(f"{seen.request}\n  {seen.result}. {seen.meaning}")
    bundle.write(DATA / f"{name}.json")
    return 0


async def verify_library(*, judge: bool, only: str | None) -> int:
    settings = get_settings()
    gateway, reason = await make_gateway(settings) if judge else (None, None)
    if judge and gateway is None:
        print(reason, file=sys.stderr)
        return 1
    fetcher = make_fetcher(settings, gateway)
    results: dict[str, Recheck] = {}
    try:
        for name, bundle in load_library().items():
            if only and name != only:
                continue
            state = await recheck(bundle, fetcher)
            if gateway is not None:
                state.bundle = bundle.model_copy(update={"claims": await rejudge(state, gateway)})
                state.bundle.write(DATA / f"{name}.json")
            results[name] = state
            print(
                f"{name}: {state.found} quotes found, {len(state.missing)} missing "
                f"{state.missing or ''}, {len(state.unreachable)} pages unreachable"
            )
    finally:
        await fetcher.aclose()
        if gateway is not None:
            await gateway.aclose()
    if not only:
        REPORT.parent.mkdir(exist_ok=True)
        REPORT.write_text(report(results))
        print(f"wrote {REPORT}")
    return 1 if any(r.missing for r in results.values()) else 0


async def work() -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessions = make_sessions(engine)
    runtime = await Runtime.create(settings, sessions)
    try:
        if runtime.worker is None:
            print(runtime.reason, file=sys.stderr)
            return 1
        await runtime.worker.run_forever()
        return 0
    finally:
        await runtime.aclose()
        await engine.dispose()


async def recent() -> int:
    engine = make_engine(get_settings().database_url)
    try:
        async with make_sessions(engine)() as session:
            rows = await session.scalars(
                select(ResearchRun).order_by(ResearchRun.created_at.desc()).limit(20)
            )
            for r in rows:
                print(r.id, f"{r.status:<10}", r.query, r.guide_slug or r.error or "")
    finally:
        await engine.dispose()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="launchpad")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    commands.add_parser("worker", help="run a research worker on its own")
    commands.add_parser("seed", help="publish the curated library")
    commands.add_parser("runs", help="list recent research runs")
    one = commands.add_parser("research", help="research an app and print progress")
    one.add_argument("query")
    keep = commands.add_parser("record", help="save a finished run, to show without a model")
    keep.add_argument("run", type=uuid.UUID)
    out = commands.add_parser("export", help="copy a generated guide into the library folder")
    out.add_argument("slug")
    edit = commands.add_parser("review", help="apply a review file and rewrite a guide")
    edit.add_argument("slug")
    edit.add_argument("--resume", type=uuid.UUID, metavar="RUN", help="continue a stopped review")
    tries = commands.add_parser("probe", help="repeat a curated guide's endpoint checks")
    tries.add_argument("guide")
    check = commands.add_parser("verify-library", help="check curated quotes against the live web")
    check.add_argument("--judge", action="store_true", help="also repeat the model's reading")
    check.add_argument("--only", metavar="GUIDE")
    args = parser.parse_args()

    configure_logging(as_json=get_settings().log_json)
    if args.command == "serve":
        import uvicorn

        uvicorn.run("launchpad.api.app:create_app", factory=True, host=args.host, port=args.port)
        return
    actions = {
        "worker": lambda: work(),
        "seed": lambda: seed(),
        "runs": lambda: recent(),
        "research": lambda: research(args.query),
        "review": lambda: review(args.slug, args.resume),
        "probe": lambda: probe_guide(args.guide),
        "record": lambda: record_run(args.run),
        "export": lambda: export(args.slug),
        "verify-library": lambda: verify_library(judge=args.judge, only=args.only),
    }
    try:
        sys.exit(asyncio.run(actions[args.command]()))
    except KeyboardInterrupt:
        sys.exit(130)
    except ConnectionError:
        sys.exit("Could not reach the database. Is Postgres running, and is DATABASE_URL right?")
    except ProgrammingError as exc:
        if "does not exist" not in str(exc):
            raise
        sys.exit("The database has no tables yet. Run: alembic upgrade head")


if __name__ == "__main__":
    main()
