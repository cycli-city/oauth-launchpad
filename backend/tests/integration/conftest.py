import asyncio
import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fakes import ScriptedGateway, acme_fetcher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from launchpad.api.app import create_app
from launchpad.config import Settings
from launchpad.db.session import make_engine, make_sessions
from launchpad.orchestrator.worker import Worker
from launchpad.runtime import Runtime

URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://launchpad:launchpad@localhost:5432/launchpad_test"
)
TABLES = (
    "research_events, evidence_claims, source_documents, node_executions, guide_versions, "
    "guides, providers, research_runs"
)


def pytest_collection_modifyitems(items):
    for item in items:
        if "integration" in str(item.path):
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def migrated():
    # Tables are emptied between tests, so refuse anything that is not clearly a test database.
    assert "test" in URL.rsplit("/", 1)[-1], "TEST_DATABASE_URL must name a test database"
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    config.attributes["database_url"] = URL

    async def empty() -> None:
        engine = make_engine(URL)
        async with engine.begin() as connection:
            await connection.execute(text("drop schema public cascade"))
            await connection.execute(text("create schema public"))
        await engine.dispose()

    asyncio.run(empty())
    command.upgrade(config, "head")


@pytest.fixture
async def sessions(migrated):
    engine = make_engine(URL)
    async with engine.begin() as connection:
        await connection.execute(text(f"truncate {TABLES} cascade"))
    yield make_sessions(engine)
    await engine.dispose()


@pytest.fixture
def gateway():
    return ScriptedGateway()


@pytest.fixture
async def worker(sessions, gateway):
    fetcher = acme_fetcher()
    yield Worker(sessions, gateway, fetcher, lease_seconds=30)
    await fetcher.aclose()


@pytest.fixture
def settings():
    return Settings(
        _env_file=None, database_url=URL, embedded_worker=False, runs_per_hour_per_client=3
    )


@pytest.fixture
async def api(sessions, gateway, worker, settings):
    app = create_app(settings)
    app.state.sessions = sessions
    app.state.runtime = Runtime(gateway, None, worker._fetcher, worker)
    transport = ASGITransport(app=app, client=("203.0.113.7", 1), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        client.app = app
        yield client


@pytest.fixture
def unknown_id():
    return uuid.uuid4()
