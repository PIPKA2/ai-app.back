"""Bounded, read-only operator reconciliation of committed wallet ledger facts."""

import argparse
import asyncio
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import ClickHouseOptions, PostgreSQLOptions
from ai_types.dtos.v1.analytics import BillingEvent
from pydantic import SecretStr
from sqlalchemy import text

from libs.datasources.postgresql.connection import PostgreSQLConnection

from .analytics_queries import LEDGER_RECONCILIATION_SOURCE, LEDGER_RECONCILIATION_TARGET

MAX_EVENTS = 10_000
MAX_WINDOW = timedelta(days=31)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

type LedgerRow = tuple[object, ...]


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    expected: int
    observed: int
    missing: int
    unexpected: int
    mismatched: int

    @property
    def matched(self) -> bool:
        return not (self.missing or self.unexpected or self.mismatched)


def ledger_row(event: BillingEvent) -> LedgerRow:
    elapsed = event.occurred_at - EPOCH
    micros = (elapsed.days * 86400 + elapsed.seconds) * 1_000_000 + elapsed.microseconds
    return (
        event.event_id,
        micros,
        event.event_type,
        event.schema_version,
        event.wallet_id,
        event.user_ref,
        event.generation_id,
        event.entry_type,
        event.unit,
        event.delta_available,
        event.delta_reserved,
        event.available_after,
        event.reserved_after,
    )


def compare(
    expected: list[LedgerRow], observed: list[LedgerRow], *, limit: int
) -> ReconciliationResult:
    if not 1 <= limit <= MAX_EVENTS or len(expected) > limit or len(observed) > limit:
        raise ValueError("Reconciliation limit exceeded; split the interval")
    source: dict[object, LedgerRow] = {}
    target: dict[object, set[LedgerRow]] = {}
    for row in expected:
        if row[0] in source:
            raise ValueError("Duplicate ledger source identity")
        source[row[0]] = row
    for row in observed:
        target.setdefault(row[0], set()).add(row)
    shared = source.keys() & target.keys()
    return ReconciliationResult(
        expected=len(source),
        observed=len(target),
        missing=len(source.keys() - target.keys()),
        unexpected=len(target.keys() - source.keys()),
        mismatched=sum(target[key] != {source[key]} for key in shared),
    )


async def reconcile(
    *,
    postgres: PostgreSQLConnection,
    clickhouse: ClickHouseConnection,
    start: datetime,
    end: datetime,
    limit: int,
) -> ReconciliationResult:
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or not start < end <= datetime.now(UTC)
        or end - start > MAX_WINDOW
        or not 1 <= limit <= MAX_EVENTS
    ):
        raise ValueError("Invalid reconciliation range or limit")
    params = {"start": start.astimezone(UTC), "end": end.astimezone(UTC), "limit": limit + 1}
    expected: list[LedgerRow] = []
    async with postgres.open() as engine:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text("SET LOCAL statement_timeout = '30s'"))
            rows = (
                await conn.execute(text(LEDGER_RECONCILIATION_SOURCE), params)
            ).mappings().all()
            if len(rows) > limit:
                raise ValueError("Reconciliation source limit exceeded")
            for row in rows:
                event = BillingEvent.model_validate(
                    {
                        **row["payload"],
                        "event_type": "billing.ledger.recorded",
                        "occurred_at": row["created_at"],
                    }
                )
                if event.event_id != row["id"]:
                    raise ValueError("Ledger source identity mismatch")
                expected.append(ledger_row(event))
    async with clickhouse.open() as client:
        result = await client.query(
            LEDGER_RECONCILIATION_TARGET,
            parameters=params,
            settings={"max_execution_time": 30, "max_memory_usage": 268435456, "readonly": 1},
        )
        observed = [
            (UUID(str(row[0])), *tuple(row[1:])) for row in result.result_rows
        ]
    return compare(expected, observed, limit=limit)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=datetime.fromisoformat)
    parser.add_argument("--end", required=True, type=datetime.fromisoformat)
    parser.add_argument("--limit", type=int, default=MAX_EVENTS)
    args = parser.parse_args()
    try:
        postgres = PostgreSQLConnection(
            options=PostgreSQLOptions(
                host=os.environ["RECONCILE_POSTGRES_HOST"],
                database=os.environ["RECONCILE_POSTGRES_DB"],
                username=os.environ["RECONCILE_POSTGRES_USER"],
                password=SecretStr(os.environ["RECONCILE_POSTGRES_PASSWORD"]),
                port=int(os.getenv("RECONCILE_POSTGRES_PORT", "5432")),
                pool_size=1,
                max_overflow=0,
            )
        )
        clickhouse = ClickHouseConnection(
            options=ClickHouseOptions(
                host=os.environ["RECONCILE_CLICKHOUSE_HOST"],
                database="analytics",
                username=os.environ["RECONCILE_CLICKHOUSE_USER"],
                password=SecretStr(os.environ["RECONCILE_CLICKHOUSE_PASSWORD"]),
                port=int(os.getenv("RECONCILE_CLICKHOUSE_PORT", "8123")),
                secure=os.getenv("RECONCILE_CLICKHOUSE_SECURE", "false").lower() == "true",
            )
        )
        report = asyncio.run(
            reconcile(
                postgres=postgres,
                clickhouse=clickhouse,
                start=args.start,
                end=args.end,
                limit=args.limit,
            )
        )
    except Exception as error:
        raise SystemExit(f"Ledger reconciliation failed: {type(error).__name__}") from None
    print(
        f"expected={report.expected} observed={report.observed} "
        f"missing={report.missing} unexpected={report.unexpected} "
        f"mismatched={report.mismatched}"
    )
    if not report.matched:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
