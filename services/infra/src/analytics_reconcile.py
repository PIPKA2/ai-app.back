"""Bounded, read-only operator reconciliation of committed analytics facts."""

import argparse
import asyncio
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import ClickHouseOptions, PostgreSQLOptions
from ai_types.dtos.v1.analytics import (
    AnalyticsEvent,
    BillingEvent,
    GenerationEvent,
    ProviderCostEvent,
    ProviderHealthEvent,
    validate_analytics_event,
)
from pydantic import SecretStr
from sqlalchemy import text

from libs.datasources.postgresql.connection import PostgreSQLConnection

from .analytics_queries import (
    COST_RECONCILIATION_TARGET,
    GENERATION_RECONCILIATION_TARGET,
    HEALTH_RECONCILIATION_TARGET,
    LEDGER_RECONCILIATION_SOURCE,
    LEDGER_RECONCILIATION_TARGET,
    PUBLISHED_RECONCILIATION_SOURCE,
)

MAX_EVENTS = 10_000
MAX_WINDOW = timedelta(days=31)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

type FactRow = tuple[object, ...]


class FactKind(StrEnum):
    LEDGER = "ledger"
    GENERATION = "generation"
    PROVIDER_COST = "provider-cost"
    PROVIDER_HEALTH = "provider-health"


TARGETS = {
    FactKind.LEDGER: LEDGER_RECONCILIATION_TARGET,
    FactKind.GENERATION: GENERATION_RECONCILIATION_TARGET,
    FactKind.PROVIDER_COST: COST_RECONCILIATION_TARGET,
    FactKind.PROVIDER_HEALTH: HEALTH_RECONCILIATION_TARGET,
}
PATTERNS = {
    FactKind.GENERATION: "generation.%",
    FactKind.PROVIDER_COST: "provider.cost.recorded",
    FactKind.PROVIDER_HEALTH: "provider.health.observed",
}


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


def timestamp_micros(value: datetime) -> int:
    elapsed = value - EPOCH
    return (elapsed.days * 86400 + elapsed.seconds) * 1_000_000 + elapsed.microseconds


def ledger_row(event: BillingEvent) -> FactRow:
    return (
        event.event_id,
        timestamp_micros(event.occurred_at),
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


def fact_row(event: AnalyticsEvent, kind: FactKind) -> FactRow:
    if kind == FactKind.LEDGER and isinstance(event, BillingEvent):
        return ledger_row(event)
    prefix = (event.event_id, timestamp_micros(event.occurred_at))
    if kind == FactKind.GENERATION and isinstance(event, GenerationEvent):
        terminal = event.terminal
        return (
            *prefix,
            event.event_type,
            event.schema_version,
            event.generation_id,
            event.attempt_id,
            event.model_id,
            event.operation or "",
            event.status,
            event.state_version,
            terminal.user_ref if terminal else None,
            terminal.model_id if terminal else None,
            terminal.provider_id if terminal else None,
            terminal.account_id if terminal else None,
            terminal.operation if terminal else None,
            terminal.quoted_credits if terminal else None,
            terminal.captured_credits if terminal else None,
            terminal.queue_latency_ms if terminal else None,
            terminal.duration_ms if terminal else None,
            terminal.attempt_duration_ms if terminal else None,
            terminal.error_code if terminal else None,
        )
    if kind == FactKind.PROVIDER_COST and isinstance(event, ProviderCostEvent):
        return (
            *prefix,
            event.provider_id,
            event.account_id,
            event.generation_id,
            event.attempt_id,
            event.cost_kind,
            event.amount,
            event.unit,
        )
    if kind == FactKind.PROVIDER_HEALTH and isinstance(event, ProviderHealthEvent):
        return (
            *prefix,
            event.provider_id,
            event.account_id,
            event.available,
            event.balance,
            event.unit,
            timestamp_micros(event.cooldown_until) if event.cooldown_until else None,
        )
    raise ValueError("Event does not match reconciliation kind")


def compare(
    expected: list[FactRow], observed: list[FactRow], *, limit: int
) -> ReconciliationResult:
    if not 1 <= limit <= MAX_EVENTS or len(expected) > limit or len(observed) > limit:
        raise ValueError("Reconciliation limit exceeded; split the interval")
    source: dict[object, FactRow] = {}
    target: dict[object, set[FactRow]] = {}
    for row in expected:
        if row[0] in source:
            raise ValueError("Duplicate analytics source identity")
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
    kind: FactKind = FactKind.LEDGER,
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
    source = LEDGER_RECONCILIATION_SOURCE
    source_params: dict[str, object] = dict(params)
    if kind != FactKind.LEDGER:
        source = PUBLISHED_RECONCILIATION_SOURCE
        source_params["event_pattern"] = PATTERNS[kind]
    expected: list[FactRow] = []
    async with postgres.open() as engine:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text("SET LOCAL statement_timeout = '30s'"))
            rows = (
                await conn.execute(text(source), source_params)
            ).mappings().all()
            if len(rows) > limit:
                raise ValueError("Reconciliation source limit exceeded")
            for row in rows:
                event = validate_analytics_event(
                    {
                        **row["payload"],
                        "event_type": (
                            "billing.ledger.recorded"
                            if kind == FactKind.LEDGER
                            else row["event_type"]
                        ),
                        "occurred_at": row["created_at"],
                    }
                )
                if event.event_id != row["id"]:
                    raise ValueError("Analytics source identity mismatch")
                expected.append(fact_row(event, kind))
    async with clickhouse.open() as client:
        result = await client.query(
            TARGETS[kind],
            parameters=params,
            settings={"max_execution_time": 30, "max_memory_usage": 268435456, "readonly": 1},
        )
        observed = [(UUID(str(row[0])), *row[1:]) for row in result.result_rows]
    return compare(expected, observed, limit=limit)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=datetime.fromisoformat)
    parser.add_argument("--end", required=True, type=datetime.fromisoformat)
    parser.add_argument("--limit", type=int, default=MAX_EVENTS)
    parser.add_argument("--kind", type=FactKind, choices=list(FactKind), default=FactKind.LEDGER)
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
                kind=args.kind,
            )
        )
    except Exception as error:
        raise SystemExit(f"Analytics reconciliation failed: {type(error).__name__}") from None
    print(
        f"expected={report.expected} observed={report.observed} "
        f"missing={report.missing} unexpected={report.unexpected} "
        f"mismatched={report.mismatched}"
    )
    if not report.matched:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
