"""Opt-in reconciliation over actual PostgreSQL and ClickHouse with scoped readers."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from ai_api.datasources.clickhouse.repositories.analytics import AnalyticsRepository
from ai_api.datasources.rabbitmq.repositories.queues import QueueRepository
from ai_api.types.dtos.analytics import (
    BillingTotal,
    GenerationCount,
    IngestionFreshness,
    ProviderCostTotal,
    ProviderHealth,
    TerminalPerformance,
)
from ai_api.types.enums.analytics import ReportKind
from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import ClickHouseOptions, PostgreSQLOptions
from ai_infra.analytics_ingest import AnalyticsWriter
from ai_infra.analytics_metrics import ingestion_snapshot, outbox_snapshot, queue_snapshot
from ai_infra.analytics_reconcile import FactKind, reconcile
from ai_types.dtos.v1.analytics import (
    BillingEvent,
    GenerationEvent,
    ProviderCostEvent,
    ProviderHealthEvent,
    TerminalGenerationFacts,
)
from anyio import CapacityLimiter
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from libs.datasources.postgresql.connection import PostgreSQLConnection


def pg(user, env):
    return PostgreSQLConnection(
        options=PostgreSQLOptions(
            host="127.0.0.1",
            database="ai_app",
            username=user,
            password=SecretStr(os.environ[env]),
            pool_size=1,
            max_overflow=0,
        )
    )


def ch(user, env):
    return ClickHouseConnection(
        options=ClickHouseOptions(
            host="127.0.0.1",
            database="analytics",
            username=user,
            password=SecretStr(os.environ[env]),
        )
    )


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("TEST_ANALYTICS_RECONCILE_DISPOSABLE") != "1",
    reason="isolated PostgreSQL and ClickHouse reconciliation stack not configured",
)
async def test_reconcile_all_fact_families_with_scoped_readers():
    at = (datetime.now(UTC) - timedelta(days=2)).replace(microsecond=123456)
    generation, wallet, provider, account, attempt = (uuid4() for _ in range(5))
    events = [
        GenerationEvent(
            schema_version=2,
            event_id=uuid4(),
            occurred_at=at,
            event_type="generation.completed",
            generation_id=generation,
            attempt_id=attempt,
            status="completed",
            state_version=5,
            terminal=TerminalGenerationFacts(
                user_ref=uuid4(), model_id=uuid4(), provider_id=provider,
                account_id=account, operation="text-to-video", quoted_credits=30,
                captured_credits=30, queue_latency_ms=10, duration_ms=100,
                attempt_duration_ms=90,
            ),
        ),
        BillingEvent(
            schema_version=1,
            event_id=uuid4(),
            occurred_at=at,
            event_type="billing.ledger.recorded",
            wallet_id=wallet,
            user_ref=uuid4(),
            generation_id=generation,
            entry_type="capture",
            unit="CREDIT",
            delta_available=0,
            delta_reserved=-30,
            available_after=70,
            reserved_after=0,
        ),
        ProviderCostEvent(
            schema_version=1,
            event_id=uuid4(),
            occurred_at=at,
            event_type="provider.cost.recorded",
            provider_id=provider,
            account_id=account,
            generation_id=generation,
            attempt_id=attempt,
            cost_kind="estimate",
            amount=Decimal("0.00000001"),
            unit="VENDOR",
        ),
        ProviderHealthEvent(
            schema_version=1,
            event_id=uuid4(),
            occurred_at=at,
            event_type="provider.health.observed",
            provider_id=provider,
            account_id=account,
            available=False,
            cooldown_until=at + timedelta(seconds=60),
        ),
    ]
    admin = pg("bootstrap_admin", "TEST_RECONCILE_PG_ADMIN_PASSWORD")
    reader = pg("fixture_reconcile", "TEST_RECONCILE_PG_READER_PASSWORD")
    target = ch("fixture_reconcile", "TEST_RECONCILE_CH_READER_PASSWORD")
    writer = AnalyticsWriter(
        connection=ch("fixture_writer", "TEST_ANALYTICS_WRITER_PASSWORD")
    )
    # Seed only synthetic sanitized outbox facts in the disposable database.
    async with admin.open() as engine:
        async with engine.begin() as conn:
            for event, aggregate in zip(
                events, (generation, wallet, attempt, account), strict=True
            ):
                payload = event.model_dump_json(
                    exclude={"event_type", "occurred_at"}, exclude_none=True
                )
                await conn.execute(
                    text("""
                        INSERT INTO integration.outbox
                            (id,event_type,aggregate_id,exchange_name,routing_key,payload,
                             created_at,published_at)
                        VALUES (:id,:event,:aggregate,'generation.events.v1',:event,
                                CAST(:payload AS jsonb),:at,:at)
                    """),
                    {
                        "id": event.event_id,
                        "event": event.event_type,
                        "aggregate": aggregate,
                        "payload": payload,
                        "at": at,
                    },
                )
    async with reader.open() as engine:
        async with engine.connect() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(text("SELECT id FROM integration.outbox LIMIT 1"))

    bounds = dict(
        postgres=reader,
        clickhouse=target,
        start=at - timedelta(seconds=1),
        end=at + timedelta(seconds=1),
        limit=10,
    )
    for kind in FactKind:
        report = await reconcile(**bounds, kind=kind)
        assert (report.expected, report.observed, report.missing) == (1, 0, 1)
        assert not report.matched

    await writer.insert(events)
    await writer.insert(events)
    for kind in FactKind:
        report = await reconcile(**bounds, kind=kind)
        assert (report.expected, report.observed) == (1, 1)
        assert report.matched

    reports = AnalyticsRepository(connection=target, limiter=CapacityLimiter(1))
    for kind, dto in (
        (ReportKind.GENERATIONS, GenerationCount),
        (ReportKind.TERMINAL_PERFORMANCE, TerminalPerformance),
        (ReportKind.BILLING, BillingTotal),
        (ReportKind.PROVIDER_COSTS, ProviderCostTotal),
        (ReportKind.PROVIDER_HEALTH, ProviderHealth),
    ):
        rows = await reports.read(
            kind=kind, start=bounds["start"], end=bounds["end"], limit=10
        )
        assert len(rows) == 1
        result = dto.model_validate(rows[0])
        if kind == ReportKind.TERMINAL_PERFORMANCE:
            assert result.terminal == result.completed == 1
            assert result.provider_id == provider and result.success_rate == 1
            assert result.quoted_credits == result.captured_credits == "30"
            assert result.queue_p99_ms == 10 and result.duration_p95_ms == 100
        elif kind == ReportKind.BILLING:
            assert result.reserved_delta == "-30"
        elif kind == ReportKind.PROVIDER_COSTS:
            assert result.total == Decimal("0.00000001")
        elif kind == ReportKind.PROVIDER_HEALTH:
            assert result.balance is None and result.cooldown_until == at + timedelta(seconds=60)


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("TEST_ANALYTICS_RECONCILE_DISPOSABLE") != "1",
    reason="isolated metrics stack not configured",
)
async def test_metrics_scoped_reads_on_real_infrastructure():
    admin = pg("bootstrap_admin", "TEST_RECONCILE_PG_ADMIN_PASSWORD")
    reader = pg("fixture_reconcile", "TEST_RECONCILE_PG_READER_PASSWORD")
    target = ch("fixture_reconcile", "TEST_RECONCILE_CH_READER_PASSWORD")
    now = datetime.now(UTC)
    at = now - timedelta(minutes=2)
    async with admin.open() as engine:
        async with engine.begin() as conn:
            for exchange, available, lease in (
                ("generation.events.v1", at, None),
                ("generation.events.v1", now + timedelta(hours=1), None),
                ("generation.events.v1", at, now + timedelta(hours=1)),
                ("generation.commands.v1", at, None),
            ):
                await conn.execute(
                    text("""
                        INSERT INTO integration.outbox
                            (id,event_type,aggregate_id,exchange_name,routing_key,payload,
                             created_at,available_at,lease_until,lease_token)
                        VALUES (:id,'generation.created',:id,:exchange,'generation.created',
                                '{}',:at,:available,:lease,:token)
                    """),
                    {
                        "id": uuid4(), "exchange": exchange, "at": at,
                        "available": available, "lease": lease,
                        "token": uuid4() if lease else None,
                    },
                )
    data = await outbox_snapshot(reader)
    assert data["pending"] == 3
    assert data["ready"] == data["leased"] == 1
    assert datetime.fromisoformat(data["oldest_at"]) == at

    reports = AnalyticsRepository(connection=target, limiter=CapacityLimiter(1))
    raw = await reports.read(
        kind=ReportKind.FRESHNESS, start=now - timedelta(days=1), end=now, limit=10
    )
    freshness = [IngestionFreshness.model_validate(row) for row in raw]
    assert len(freshness) == 4
    assert next(item for item in freshness if item.family == "generation").latest_event_at
    observed = await ingestion_snapshot(target, now=now)
    assert len(observed) == 4
    assert next(row for row in observed if row["family"] == "generation")[
        "latest_event_at"
    ] is not None
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:15672",
        auth=("fixture_monitor", os.environ["TEST_ANALYTICS_MONITOR_PASSWORD"]),
        timeout=5,
        trust_env=False,
    ) as client:
        # Management statistics are sampled asynchronously; absent fields are
        # not treated as zero. Allow the disposable broker to publish a sample.
        async with asyncio.timeout(30):
            while True:
                try:
                    queues = await queue_snapshot(client, vhost="/")
                    break
                except ValueError:
                    await asyncio.sleep(1)
        observations = await QueueRepository(
            client=client, vhost="/", limiter=CapacityLimiter(1)
        ).observed(provider=None)
        assert len(observations) == 2 and all(item.provisioned for item in observations)
        assert all(item.messages_ready == item.messages_unacknowledged == 0
                   for item in observations)
        assert all(
            value["messages_ready"] == value["messages_unacknowledged"] == 0
            for value in queues.values()
        )
