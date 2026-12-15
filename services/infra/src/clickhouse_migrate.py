"""Apply idempotent analytics DDL as an explicit deployment job."""

import asyncio
from os import environ
from pathlib import Path

from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import ClickHouseOptions
from pydantic import SecretStr


async def run() -> None:
    root = Path(environ.get("CLICKHOUSE_MIGRATIONS_DIR", "services/infra/clickhouse/migrations"))
    paths = sorted(root.glob("*.sql"))
    if not paths:
        raise RuntimeError("No ClickHouse migrations found")
    async with ClickHouseConnection(
        options=ClickHouseOptions(
            host=environ["CLICKHOUSE_HOST"],
            database="analytics",
            username=environ["CLICKHOUSE_USER"],
            password=SecretStr(environ["CLICKHOUSE_PASSWORD"]),
        )
    ).open() as client:
        for path in paths:
            await client.command(path.read_text().strip().removesuffix(";"))
            print(f"Applied {path.name}")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
