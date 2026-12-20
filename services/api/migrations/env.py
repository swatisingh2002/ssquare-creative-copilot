from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from copilot_api import aio
from copilot_api.config import get_settings
from copilot_api.db import models  # noqa: F401  (registers tables)
from copilot_api.db.base import Base
from sqlalchemy.ext.asyncio import create_async_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata

# Tables owned by langgraph-checkpoint-postgres (created by its own setup()).
EXTERNAL_TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}


def include_object(obj, name, type_, reflected, compare_to):
    return not (type_ == "table" and name in EXTERNAL_TABLES)


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or get_settings().async_database_url


def run_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True,
                      include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()


def _do_run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, include_object=include_object,
                      compare_type=True)
    with context.begin_transaction():
        # Two API replicas starting together must not migrate concurrently: serialise on an advisory lock
        # that is released when this transaction ends.
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(7270017)")
        context.run_migrations()


async def run_online() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as conn:
        await conn.run_sync(_do_run)
    await engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    aio.run(run_online())
