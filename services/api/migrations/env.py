import asyncio
from os import environ

from alembic import context
from sqlalchemy.engine import Connection

from ai_config.options import PostgreSQLOptions
from libs.datasources.postgresql.connection import PostgreSQLConnection
from libs.datasources.postgresql.base import Base
from ai_api.datasources.postgresql import models  # noqa: F401 - register service-owned metadata


target_metadata = Base.metadata


def run_migrations_offline() -> None:
    # Generate SQL without reading any runtime secrets.
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def migrate(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    options = PostgreSQLOptions(
        host=environ["POSTGRES_HOST"],
        database=environ["POSTGRES_DB"],
        username=environ["POSTGRES_MIGRATION_USER"],
        password=environ["POSTGRES_MIGRATION_PASSWORD"],
    )
    async with PostgreSQLConnection(options=options).open() as engine:
        async with engine.connect() as connection:
            await connection.run_sync(migrate)


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
