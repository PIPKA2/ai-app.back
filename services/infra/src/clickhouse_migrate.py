"""Explicit, single-operator ClickHouse migrations with checksum verification."""

import asyncio
import hashlib
import re
from os import environ
from pathlib import Path
from typing import TYPE_CHECKING

from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import ClickHouseOptions
from pydantic import SecretStr

if TYPE_CHECKING:
    from clickhouse_connect.driver.asyncclient import AsyncClient

LEDGER = "analytics.schema_migrations"
CREATE_LEDGER = """
CREATE TABLE IF NOT EXISTS analytics.schema_migrations
(
    version String,
    checksum FixedString(64),
    applied_at DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (version, checksum)
"""


async def apply(client: "AsyncClient", root: Path) -> None:
    paths = sorted(root.glob("*.sql"))
    if not paths:
        raise RuntimeError("No ClickHouse migrations found")
    migrations: dict[str, tuple[str, str]] = {}
    versions: set[str] = set()
    for path in paths:
        if not re.fullmatch(r"[0-9]{4}_[a-z0-9_]+\.sql", path.name):
            raise RuntimeError("Invalid migration name")
        version = path.name[:4]
        if version in versions:
            raise RuntimeError("Duplicate migration version")
        versions.add(version)
        raw = path.read_bytes()
        migrations[path.name] = (
            hashlib.sha256(raw).hexdigest(),
            raw.decode("utf-8").strip().removesuffix(";"),
        )

    await client.command(CREATE_LEDGER)
    result = await client.query(f"SELECT DISTINCT version, toString(checksum) FROM {LEDGER}")
    applied: dict[str, str] = {}
    for version, checksum in result.result_rows:
        # FixedString is returned as bytes by some clickhouse-connect versions.
        if isinstance(checksum, bytes):
            checksum = checksum.decode("ascii")
        if (
            version not in migrations
            or migrations[version][0] != checksum
            or (version in applied and applied[version] != checksum)
        ):
            raise RuntimeError("ClickHouse migration history diverged")
        applied[version] = checksum

    # Reject missing historical revisions before executing any new DDL.
    if tuple(applied_name for applied_name in migrations if applied_name in applied) != tuple(
        list(migrations)[: len(applied)]
    ):
        raise RuntimeError("Noncontiguous ClickHouse migration history")
    for name, (checksum, ddl) in migrations.items():
        if name in applied:
            continue
        # DDL and ledger cannot commit atomically in ClickHouse. Every
        # migration must be idempotent; retry after an ambiguous DDL response.
        await client.command(ddl)
        await client.insert(
            LEDGER,
            [[name, checksum]],
            column_names=["version", "checksum"],
            settings={"async_insert": 0},
        )
        print(f"Applied {name}")


async def run() -> None:
    root = Path(environ.get("CLICKHOUSE_MIGRATIONS_DIR", "services/infra/clickhouse/migrations"))
    async with ClickHouseConnection(
        options=ClickHouseOptions(
            host=environ["CLICKHOUSE_HOST"],
            database="analytics",
            username=environ["CLICKHOUSE_USER"],
            password=SecretStr(environ["CLICKHOUSE_PASSWORD"]),
        )
    ).open() as client:
        await apply(client, root)


def main() -> None:
    try:
        asyncio.run(run())
    except Exception as error:
        raise SystemExit(f"ClickHouse migration failed: {type(error).__name__}") from None


if __name__ == "__main__":
    main()
