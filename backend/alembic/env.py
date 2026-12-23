"""Alembic environment: async engine, URL from the application's own settings."""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from launchpad.config import get_settings
from launchpad.db.session import make_engine
from launchpad.db.tables import Base


def _migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _online() -> None:
    url = context.config.attributes.get("database_url") or get_settings().database_url
    engine = make_engine(url)
    async with engine.connect() as connection:
        await connection.run_sync(_migrate)
    await engine.dispose()


asyncio.run(_online())
