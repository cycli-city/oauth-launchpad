"""HTTP API."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import structlog
from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.research import looks_like_site
from ..config import Settings, get_settings
from ..db import guides, runs
from ..db.session import SessionFactory, make_engine, make_sessions
from ..db.tables import ACTIVE_STATUSES, EvidenceClaim, ResearchRun, SourceDocument
from ..domain.assessment import ARTIFACT_WEIGHT, RULES
from ..domain.catalog import STEP_PRICES
from ..domain.guide import Guide
from ..domain.markdown import to_markdown
from ..logs import configure_logging
from ..net.url_guard import BlockedUrl, normalize_url
from ..orchestrator.pipeline import PIPELINE
from ..runtime import Runtime
from .errors import Problem, install

log = structlog.get_logger(__name__)

STREAM_POLL_SECONDS = 0.5
STREAM_KEEPALIVE_SECONDS = 15


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    configure_logging(as_json=settings.log_json)
    engine = make_engine(settings.database_url)
    app.state.sessions = make_sessions(engine)
    runtime = await Runtime.create(settings, app.state.sessions)
    app.state.runtime = runtime
    worker = (
        asyncio.create_task(runtime.worker.run_forever())
        if runtime.worker and settings.embedded_worker
        else None
    )
    try:
        yield
    finally:
        if worker:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        await runtime.aclose()
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="OAuth Launchpad", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "Last-Event-ID"],
    )
    install(app)
    _routes(app)
    return app


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as session:
        yield session


Session = Annotated[AsyncSession, Depends(get_session)]


class RunRequest(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    # Research again even though a guide exists.
    force: bool = False

    @field_validator("query")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2 or not any(c.isalnum() for c in value):
            raise ValueError("enter an app name or website")
        return value


class RunAccepted(BaseModel):
    kind: Literal["existing", "run"]
    slug: str | None = None
    run_id: uuid.UUID | None = None
    joined: bool = False


def client_address(request: Request, hops: int) -> str:
    """The caller's address. Only as many forwarded entries as we have proxies are believed."""
    if hops:
        chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p]
        if len(chain) >= hops:
            return chain[-hops]
    return request.client.host if request.client else "unknown"


def _client_hash(request: Request, settings: Settings) -> str:
    address = client_address(request, settings.trusted_proxy_hops)
    key = settings.rate_limit_salt.get_secret_value().encode()
    return hmac.new(key, address.encode(), hashlib.sha256).hexdigest()


def target_key(query: str) -> str:
    if looks_like_site(query):
        return normalize_url(query).split("/")[2].removeprefix("www.")
    return " ".join(query.lower().split())


def _run_view(run: ResearchRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "query": run.query,
        "status": run.status,
        "error": run.error,
        "model": run.model,
        "usage": run.usage or {},
        "profile": run.profile,
        "guide_slug": run.guide_slug,
        "cancel_requested": run.cancel_requested,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
    }


def _routes(app: FastAPI) -> None:
    @app.get("/api/health")
    async def health(session: Session) -> dict[str, str]:
        await session.execute(text("select 1"))
        return {"status": "ok"}

    @app.get("/api/meta")
    async def meta(request: Request) -> dict[str, Any]:
        """What this deployment can do, and the numbers behind the scores."""
        runtime: Runtime = request.app.state.runtime
        return {
            "live_research": runtime.gateway is not None,
            "live_research_reason": runtime.reason,
            "pipeline": [
                {"key": n.key, "label": n.label, "needs": [*n.needs, *n.after]} for n in PIPELINE
            ],
            "dimensions": [
                {
                    "key": r.key,
                    "label": r.label,
                    "weight": r.weight,
                    "levels": [
                        {"value": v, "level": level, "meaning": meaning}
                        for v, (level, meaning) in r.levels.items()
                    ],
                }
                for r in RULES
            ]
            + [
                {
                    "key": "review_artifacts",
                    "label": "Review paperwork",
                    "weight": ARTIFACT_WEIGHT,
                    "levels": [
                        {"value": "1-2", "level": 1, "meaning": "One or two items to prepare."},
                        {"value": "3-4", "level": 2, "meaning": "Three or four items."},
                        {"value": "5-6", "level": 3, "meaning": "Five or six items."},
                        {"value": "7+", "level": 4, "meaning": "Seven or more items."},
                    ],
                }
            ],
            "steps": [
                {
                    "kind": kind,
                    "low": p.low,
                    "high": p.high,
                    "actor": p.actor,
                    "reason": p.reason,
                }
                for kind, p in STEP_PRICES.items()
            ],
        }

    @app.get("/api/guides")
    async def list_all(session: Session) -> dict[str, Any]:
        rows = await guides.list_guides(session)
        return {
            "guides": [
                {
                    "slug": r.slug,
                    "origin": r.origin,
                    "version": r.current_version,
                    "updated_at": r.updated_at,
                    **r.card,
                }
                for r in rows
            ]
        }

    async def load(session: AsyncSession, slug: str, version: int | None) -> dict[str, Any]:
        found = await guides.get_guide(session, slug, version)
        if found is None:
            raise Problem(404, "guide_not_found", "There is no guide at this address.")
        row, snapshot = found
        return {
            "slug": row.slug,
            "version": snapshot.version,
            "latest_version": row.current_version,
            "published_at": snapshot.created_at,
            "guide": snapshot.content,
        }

    @app.get("/api/guides/{slug}.md", response_class=PlainTextResponse)
    async def markdown(
        slug: str, session: Session, version: Annotated[int | None, Query(ge=1)] = None
    ) -> Response:
        data = await load(session, slug, version)
        body = to_markdown(Guide.model_validate(data["guide"]))
        return PlainTextResponse(body, media_type="text/markdown; charset=utf-8")

    @app.get("/api/guides/{slug}")
    async def guide(
        slug: str, session: Session, version: Annotated[int | None, Query(ge=1)] = None
    ) -> dict[str, Any]:
        return await load(session, slug, version)

    @app.post("/api/runs", status_code=202)
    async def start(
        body: RunRequest,
        request: Request,
        session: Session,
        idempotency_key: Annotated[str | None, Header(max_length=100)] = None,
    ) -> RunAccepted:
        settings: Settings = request.app.state.settings
        runtime: Runtime = request.app.state.runtime
        if "://" in body.query or looks_like_site(body.query):
            try:
                normalize_url(body.query)
            except BlockedUrl as exc:
                raise Problem(422, "blocked_url", f"That address can't be used: {exc}.") from exc
        if not body.force:
            existing = await guides.find_existing(session, body.query)
            if existing is not None:
                return RunAccepted(kind="existing", slug=existing.slug)
        if runtime.gateway is None:
            raise Problem(503, "live_research_off", runtime.reason or "Live research is off.")
        client = _client_hash(request, settings)
        mine, today, active = await runs.usage_counts(session, client)
        key = target_key(body.query)
        joining = await session.scalar(
            select(ResearchRun.id).where(
                ResearchRun.target_key == key, ResearchRun.status.in_(ACTIVE_STATUSES)
            )
        )
        if joining is None:
            _enforce_limits(settings, mine, today, active)
        run, created = await runs.create_run(
            session,
            query=body.query,
            target_key=key,
            client_hash=client,
            idempotency_key=idempotency_key,
        )
        await session.commit()
        return RunAccepted(kind="run", run_id=run.id, joined=not created)

    @app.get("/api/runs")
    async def recent(session: Session) -> dict[str, Any]:
        rows = await session.scalars(
            select(ResearchRun).order_by(ResearchRun.created_at.desc()).limit(12)
        )
        return {"runs": [_run_view(r) for r in rows]}

    async def find_run(session: AsyncSession, run_id: uuid.UUID) -> ResearchRun:
        run = await session.get(ResearchRun, run_id)
        if run is None:
            raise Problem(404, "run_not_found", "There is no research run with this id.")
        return run

    @app.get("/api/runs/{run_id}")
    async def run_detail(run_id: uuid.UUID, session: Session) -> dict[str, Any]:
        run = await find_run(session, run_id)
        nodes = {n.node: n for n in await runs.get_nodes(session, run_id)}
        return {
            **_run_view(run),
            "nodes": [
                {
                    "key": spec.key,
                    "label": spec.label,
                    "status": nodes[spec.key].status if spec.key in nodes else "pending",
                    "attempts": nodes[spec.key].attempts if spec.key in nodes else 0,
                    "error": nodes[spec.key].error if spec.key in nodes else None,
                    "usage": nodes[spec.key].usage if spec.key in nodes else None,
                    "started_at": nodes[spec.key].started_at if spec.key in nodes else None,
                    "finished_at": nodes[spec.key].finished_at if spec.key in nodes else None,
                }
                for spec in PIPELINE
            ],
        }

    @app.get("/api/runs/{run_id}/evidence")
    async def evidence(run_id: uuid.UUID, session: Session) -> dict[str, Any]:
        """Everything the run recorded, refused claims included."""
        await find_run(session, run_id)
        sources = await session.scalars(
            select(SourceDocument.meta).where(SourceDocument.run_id == run_id)
        )
        claims = await session.scalars(
            select(EvidenceClaim.payload).where(EvidenceClaim.run_id == run_id)
        )
        return {
            "sources": sorted(sources, key=lambda s: int(s["id"][1:])),
            "claims": sorted(claims, key=lambda c: int(c["id"][1:])),
        }

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel(run_id: uuid.UUID, session: Session) -> dict[str, Any]:
        run = await runs.request_cancel(session, run_id)
        if run is None:
            raise Problem(404, "run_not_found", "There is no research run with this id.")
        await session.commit()
        return _run_view(run)

    @app.post("/api/runs/{run_id}/resume")
    async def resume(run_id: uuid.UUID, request: Request, session: Session) -> dict[str, Any]:
        """Continue a stopped run from its last finished stage."""
        settings: Settings = request.app.state.settings
        runtime: Runtime = request.app.state.runtime
        if runtime.gateway is None:
            raise Problem(503, "live_research_off", runtime.reason or "Live research is off.")
        run = await find_run(session, run_id)
        if run.status not in runs.RESUMABLE:
            raise Problem(
                409, "not_resumable", "This run is not stopped, so there is nothing to continue."
            )
        _, today, active = await runs.usage_counts(session, _client_hash(request, settings))
        # It was already counted against its owner's hourly limit when it was first started.
        _enforce_limits(settings, 0, today, active)
        try:
            await runs.resume_run(session, run_id)
            await session.commit()
        except IntegrityError as exc:
            raise Problem(
                409, "already_running", "Someone else is researching this app right now."
            ) from exc
        return _run_view(await find_run(session, run_id))

    @app.get("/api/runs/{run_id}/events")
    async def events(
        run_id: uuid.UUID,
        request: Request,
        after: Annotated[int, Query(ge=0)] = 0,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        # Not the shared dependency: that would hold a database connection for as long as the
        # stream is open.
        async with request.app.state.sessions() as session:
            await find_run(session, run_id)
        # A reconnecting browser says where it stopped, so no event is lost or repeated.
        start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after
        return StreamingResponse(
            _stream(request, request.app.state.sessions, run_id, start),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )


def _enforce_limits(settings: Settings, mine: int, today: int, active: int) -> None:
    if mine >= settings.runs_per_hour_per_client:
        raise Problem(
            429,
            "client_limit",
            "You've started the most research runs allowed in an hour. Try again later.",
            headers={"Retry-After": "3600"},
        )
    if today >= settings.runs_per_day_total:
        raise Problem(
            429,
            "daily_limit",
            "Today's research budget is used up. The library still works.",
            headers={"Retry-After": "86400"},
        )
    if active >= settings.max_active_runs:
        raise Problem(
            429,
            "busy",
            "Too many research runs are in progress. Try again in a few minutes.",
            headers={"Retry-After": "120"},
        )


async def _stream(
    request: Request, sessions: SessionFactory, run_id: uuid.UUID, seq: int
) -> AsyncIterator[str]:
    """Server-sent events read from the event table, so any API process can serve any run."""
    quiet = 0.0
    while not await request.is_disconnected():
        async with sessions() as session:
            # Status first: if the run ends in between, its last events are still read below.
            status = await session.scalar(
                select(ResearchRun.status).where(ResearchRun.id == run_id)
            )
            batch = await runs.events_after(session, run_id, seq)
        for event in batch:
            seq = event.seq
            payload = json.dumps(
                {
                    "seq": event.seq,
                    "type": event.type,
                    "node": event.node,
                    "at": event.at.isoformat(),
                    "data": event.data,
                }
            )
            yield f"id: {event.seq}\ndata: {payload}\n\n"
        if status not in ACTIVE_STATUSES and not batch:
            yield "event: end\ndata: {}\n\n"
            return
        if batch:
            quiet = 0
            continue
        quiet += STREAM_POLL_SECONDS
        if quiet >= STREAM_KEEPALIVE_SECONDS:
            quiet = 0
            yield ": keep-alive\n\n"
        await asyncio.sleep(STREAM_POLL_SECONDS)
