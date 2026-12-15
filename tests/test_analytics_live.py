"""Opt-in real broker + ClickHouse test against a fresh disposable stack."""

import asyncio
import os
import subprocess
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import ClickHouseOptions, RabbitMQOptions
from ai_infra.analytics_ingest import QUEUE, AnalyticsConsumer, AnalyticsWriter
from ai_infra.analytics_metrics import queue_snapshot
from ai_infra.analytics_provision import QUARANTINE
from ai_infra.analytics_provision import provision as provision_analytics
from ai_infra.analytics_queries import (
    BILLING_TOTALS,
    COST_RECONCILIATION_TARGET,
    GENERATION_RECONCILIATION_TARGET,
    HEALTH_RECONCILIATION_TARGET,
    LEDGER_RECONCILIATION_TARGET,
    PROVIDER_COST_TOTALS,
    PROVIDER_HEALTH_LATEST,
    TERMINAL_COUNTS,
)
from ai_infra.analytics_reconcile import FactKind, compare, fact_row, ledger_row
from ai_infra.clickhouse_migrate import apply
from ai_infra.rabbitmq_topology import provision
from ai_rabbitmq.connection import RabbitMQConnection
from ai_rabbitmq.publisher import RabbitMQPublisher
from ai_types.dtos.v1.analytics import (
    BillingEvent,
    GenerationEvent,
    ProviderCostEvent,
    ProviderHealthEvent,
    TerminalGenerationFacts,
)
from pydantic import SecretStr


def ch_options(user, password):
    return ClickHouseOptions(
        host="127.0.0.1",
        database="analytics",
        username=user,
        password=SecretStr(password),
    )


def broker_options(user, password):
    return RabbitMQOptions(host="127.0.0.1", username=user, password=SecretStr(password))


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("TEST_ANALYTICS_DISPOSABLE") != "1", reason="disposable analytics not configured"
)
async def test_live_analytics_dedup_and_quarantine():
    admin_password = os.environ["TEST_ANALYTICS_ADMIN_PASSWORD"]
    writer_password = os.environ["TEST_ANALYTICS_WRITER_PASSWORD"]
    publisher_password = os.environ["TEST_ANALYTICS_PUBLISHER_PASSWORD"]
    consumer_password = os.environ["TEST_ANALYTICS_CONSUMER_PASSWORD"]
    with httpx.Client(
        base_url="http://127.0.0.1:15672",
        auth=("fixture_admin", admin_password),
        timeout=10,
        trust_env=False,
    ) as client:
        provision(
            client,
            provider="mock",
            vhost="/",
            publisher="fixture_publisher",
            worker="fixture_worker",
            administrator="fixture_admin",
        )
        provision_analytics(
            client,
            vhost="/",
            consumer="fixture_analytics",
            administrator="fixture_admin",
        )

    admin_ch = ClickHouseConnection(options=ch_options("fixture_admin", admin_password))
    writer_ch = ClickHouseConnection(options=ch_options("fixture_writer", writer_password))
    async with admin_ch.open() as client:
        migrations = Path(__file__).resolve().parents[1] / "services/infra/clickhouse/migrations"
        await apply(client, migrations)
        await apply(client, migrations)
        assert (await client.query("SELECT count() FROM analytics.schema_migrations")).result_rows[
            0
        ][0] == 7
        await client.command("SYSTEM STOP MERGES analytics.domain_events")
        await client.command("SYSTEM STOP MERGES analytics.billing_events")
        await client.command("SYSTEM STOP MERGES analytics.provider_cost_events")
        await client.command("SYSTEM STOP MERGES analytics.provider_health_events")
        # Test-only user and password, created by the isolated workflow.
        await client.command("GRANT INSERT ON analytics.domain_events TO fixture_writer")
        await client.command("GRANT INSERT ON analytics.billing_events TO fixture_writer")
        await client.command("GRANT INSERT ON analytics.provider_cost_events TO fixture_writer")
        await client.command("GRANT INSERT ON analytics.provider_health_events TO fixture_writer")
    try:
        now = datetime.now(UTC)
        event = GenerationEvent(
            schema_version=2,
            event_id=uuid4(),
            generation_id=uuid4(),
            attempt_id=uuid4(),
            event_type="generation.completed",
            occurred_at=now,
            status="completed",
            state_version=5,
            terminal=TerminalGenerationFacts(
                user_ref=uuid4(), model_id=uuid4(), provider_id=uuid4(), account_id=uuid4(),
                operation="text-to-image", quoted_credits=30, captured_credits=30,
                queue_latency_ms=10, duration_ms=1500, attempt_duration_ms=1490,
            ),
        )
        ledger = BillingEvent(
            schema_version=1,
            event_id=uuid4(),
            event_type="billing.ledger.recorded",
            occurred_at=now,
            wallet_id=uuid4(),
            user_ref=uuid4(),
            generation_id=event.generation_id,
            entry_type="capture",
            unit="CREDIT",
            delta_available=0,
            delta_reserved=-30,
            available_after=70,
            reserved_after=0,
        )
        provider, account = uuid4(), uuid4()
        cost = ProviderCostEvent(
            schema_version=1,
            event_id=uuid4(),
            occurred_at=now,
            event_type="provider.cost.recorded",
            provider_id=provider,
            account_id=account,
            generation_id=event.generation_id,
            attempt_id=uuid4(),
            cost_kind="estimate",
            amount=Decimal("0.00000001"),
            unit="VENDOR",
        )
        health = ProviderHealthEvent(
            schema_version=1,
            event_id=uuid4(),
            occurred_at=now,
            event_type="provider.health.observed",
            provider_id=provider,
            account_id=account,
            available=True,
            balance=Decimal("100"),
            unit="VENDOR",
        )
        unavailable = health.model_copy(
            update={
                "event_id": uuid4(),
                "occurred_at": now + timedelta(seconds=1),
                "available": False,
                "balance": None,
                "unit": None,
                "cooldown_until": now + timedelta(seconds=60),
            }
        )
        stop = asyncio.Event()
        consumer = AnalyticsConsumer(writer=AnalyticsWriter(connection=writer_ch))
        publisher_conn = RabbitMQConnection(
            options=broker_options("fixture_publisher", publisher_password)
        )
        consumer_conn = RabbitMQConnection(
            options=broker_options("fixture_analytics", consumer_password)
        )
        async with publisher_conn.open() as publisher, consumer_conn.open() as subscriber:
            async with (
                publisher.channel(publisher_confirms=True, on_return_raises=True) as pub_channel,
                subscriber.channel() as sub_channel,
            ):
                exchange = await pub_channel.get_exchange("generation.events.v1", ensure=False)
                sender = RabbitMQPublisher(exchange=exchange)
                queue = await sub_channel.get_queue(QUEUE, ensure=False)
                # Separate inserts emulate a redelivery after an ambiguous ACK.
                # ReplacingMergeTree may collapse duplicate keys within one insert.
                async with asyncio.timeout(30):
                    for item in (event, ledger, cost, health, unavailable, event, ledger, cost):
                        await sender.publish(
                            message_id=item.event_id,
                            routing_key=item.event_type,
                            body=item.model_dump_json(exclude_none=True).encode(),
                        )
                        while True:
                            batch = await consumer.collect(queue, stop)
                            if batch:
                                assert len(batch) == 1
                                await consumer.flush(batch, stop)
                                break
                            await asyncio.sleep(0.2)
                    await sender.publish(
                        message_id=uuid4(), routing_key=event.event_type, body=b"invalid"
                    )
                    await consumer.collect(queue, stop)

        async with admin_ch.open() as client:
            raw = await client.query("SELECT count() FROM analytics.domain_events")
            assert raw.result_rows[0][0] == 2
            report = await client.query(
                TERMINAL_COUNTS,
                parameters={"start": now - timedelta(minutes=1), "end": now + timedelta(minutes=1)},
            )
            assert report.result_rows == [("completed", 1)]
            raw_billing = await client.query("SELECT count() FROM analytics.billing_events")
            assert raw_billing.result_rows[0][0] == 2
            totals = await client.query(
                BILLING_TOTALS,
                parameters={"start": now - timedelta(minutes=1), "end": now + timedelta(minutes=1)},
            )
            assert totals.result_rows == [("CREDIT", "capture", 1, 0, -30)]
            # The reconciliation target collapses identical raw redeliveries
            # without relying on background ReplacingMergeTree merges.
            projected = await client.query(
                LEDGER_RECONCILIATION_TARGET,
                parameters={
                    "start": now - timedelta(minutes=1),
                    "end": now + timedelta(minutes=1),
                    "limit": 11,
                },
            )
            observed = [tuple(row) for row in projected.result_rows]
            assert compare([ledger_row(ledger)], observed, limit=10).matched
            window = {"start": now - timedelta(minutes=1), "end": now + timedelta(minutes=1)}
            cost_totals = await client.query(PROVIDER_COST_TOTALS, parameters=window)
            assert cost_totals.result_rows == [
                (provider, "VENDOR", "estimate", 1, Decimal("0.00000001"))
            ]
            latest = await client.query(PROVIDER_HEALTH_LATEST, parameters=window)
            assert len(latest.result_rows) == 1
            assert latest.result_rows[0][:2] == (provider, account)
            assert latest.result_rows[0][2][:3] == (False, None, None)
            for kind, query, facts in (
                (FactKind.GENERATION, GENERATION_RECONCILIATION_TARGET, [event]),
                (FactKind.PROVIDER_COST, COST_RECONCILIATION_TARGET, [cost]),
                (FactKind.PROVIDER_HEALTH, HEALTH_RECONCILIATION_TARGET, [health, unavailable]),
            ):
                projection = await client.query(query, parameters={**window, "limit": 11})
                expected = [fact_row(fact, kind) for fact in facts]
                observed = [tuple(row) for row in projection.result_rows]
                assert compare(expected, observed, limit=10).matched
        admin_broker = RabbitMQConnection(
            options=broker_options("fixture_admin", admin_password)
        )
        async with admin_broker.open() as broker, broker.channel() as channel:
            quarantine = await channel.get_queue(QUARANTINE, ensure=False)
            async with asyncio.timeout(15):
                while True:
                    message = await quarantine.get(fail=False, timeout=5)
                    if message is not None:
                        assert message.body == b"invalid"
                        await message.ack()
                        break
                    await asyncio.sleep(0.2)
    finally:
        async with admin_ch.open() as client:
            await client.command("SYSTEM START MERGES analytics.domain_events")
            await client.command("SYSTEM START MERGES analytics.billing_events")
            await client.command("SYSTEM START MERGES analytics.provider_cost_events")
            await client.command("SYSTEM START MERGES analytics.provider_health_events")


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("TEST_ANALYTICS_DISPOSABLE") != "1"
    or os.getenv("TEST_M3_CLICKHOUSE_RESTART") != "disposable",
    reason="requires dedicated disposable m3-ch CI container",
)
@pytest.mark.parametrize(
    "sustained",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                os.getenv("TEST_M3_SUSTAINED_OUTAGE") != "1",
                reason="explicit ten-minute outage acceptance only",
            ),
            id="ten-minute-outage",
        ),
    ],
)
async def test_clickhouse_restart_retains_unacked_delivery(sustained):
    admin_password = os.environ["TEST_ANALYTICS_ADMIN_PASSWORD"]
    writer_password = os.environ["TEST_ANALYTICS_WRITER_PASSWORD"]
    publisher_password = os.environ["TEST_ANALYTICS_PUBLISHER_PASSWORD"]
    consumer_password = os.environ["TEST_ANALYTICS_CONSUMER_PASSWORD"]
    with httpx.Client(
        base_url="http://127.0.0.1:15672",
        auth=("fixture_admin", admin_password),
        timeout=10,
        trust_env=False,
    ) as client:
        provision(
            client,
            provider="mock",
            vhost="/",
            publisher="fixture_publisher",
            worker="fixture_worker",
            administrator="fixture_admin",
        )
        provision_analytics(
            client, vhost="/", consumer="fixture_analytics", administrator="fixture_admin"
        )

    admin_ch = ClickHouseConnection(options=ch_options("fixture_admin", admin_password))
    writer_ch = ClickHouseConnection(options=ch_options("fixture_writer", writer_password))
    async with admin_ch.open() as client:
        migrations = Path(__file__).resolve().parents[1] / "services/infra/clickhouse/migrations"
        await apply(client, migrations)
        await client.command("GRANT INSERT ON analytics.domain_events TO fixture_writer")

    now = datetime.now(UTC)
    event = GenerationEvent(
        schema_version=1,
        event_id=uuid4(),
        generation_id=uuid4(),
        attempt_id=uuid4(),
        event_type="generation.completed",
        occurred_at=now,
        status="completed",
        state_version=5,
    )
    extra = [
        event.model_copy(update={
            "event_id": uuid4(), "generation_id": uuid4(), "attempt_id": uuid4(),
        })
        for _ in range(20 if sustained else 0)
    ]
    failed = asyncio.Event()
    stop = asyncio.Event()
    failures = 0

    class ObservedWriter(AnalyticsWriter):
        async def insert(self, events):
            nonlocal failures
            try:
                await super().insert(events)
            except Exception:
                failures += 1
                failed.set()
                raise

    consumer = AnalyticsConsumer(writer=ObservedWriter(connection=writer_ch))
    publisher_conn = RabbitMQConnection(
        options=broker_options("fixture_publisher", publisher_password)
    )
    consumer_conn = RabbitMQConnection(
        options=broker_options("fixture_analytics", consumer_password)
    )
    async with publisher_conn.open() as publisher, consumer_conn.open() as subscriber:
        async with (
            publisher.channel(publisher_confirms=True, on_return_raises=True) as pub_channel,
            subscriber.channel() as sub_channel,
        ):
            exchange = await pub_channel.get_exchange("generation.events.v1", ensure=False)
            sender = RabbitMQPublisher(exchange=exchange)
            queue = await sub_channel.get_queue(QUEUE, ensure=False)
            await sender.publish(
                message_id=event.event_id,
                routing_key=event.event_type,
                body=event.model_dump_json(exclude_none=True).encode(),
            )
            async with asyncio.timeout(15):
                batch = await consumer.collect(queue, stop)
                while not batch:
                    await asyncio.sleep(0.2)
                    batch = await consumer.collect(queue, stop)
            assert len(batch) == 1 and batch[0][1] == event
            delivery = batch[0][0]
            flush_task = None
            try:
                await asyncio.to_thread(
                    subprocess.run,
                    ["docker", "stop", "-t", "5", "m3-ch"],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
                flush_task = asyncio.create_task(consumer.flush(batch, stop))
                await asyncio.wait_for(failed.wait(), timeout=60)
                assert not delivery.processed
                assert not flush_task.done()
                if sustained:
                    # Real stopped container, not a mocked exception or accelerated clock.
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + 600
                    for item in extra:
                        await sender.publish(
                            message_id=item.event_id,
                            routing_key=item.event_type,
                            body=item.model_dump_json(exclude_none=True).encode(),
                        )
                    while loop.time() < deadline:
                        await asyncio.sleep(min(10, max(0, deadline - loop.time())))
                        assert not delivery.processed
                        assert not flush_task.done()
                    assert failures > 1
                    async with httpx.AsyncClient(
                        base_url="http://127.0.0.1:15672",
                        auth=("fixture_monitor", os.environ["TEST_ANALYTICS_MONITOR_PASSWORD"]),
                        timeout=5,
                        trust_env=False,
                    ) as monitor:
                        queued = await queue_snapshot(monitor, vhost="/")
                        assert queued[QUEUE]["messages_ready"] == len(extra)
                        assert queued[QUEUE]["messages_unacknowledged"] == 1
            finally:
                # Restore the isolated database even on a failed assertion.
                await asyncio.to_thread(
                    subprocess.run,
                    ["docker", "start", "m3-ch"],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
                if flush_task is not None:
                    try:
                        await asyncio.wait_for(flush_task, timeout=90)
                    finally:
                        if not sustained:
                            stop.set()
            assert delivery.processed
            if sustained:
                try:
                    remaining = {item.event_id for item in extra}
                    async with asyncio.timeout(90):
                        while remaining:
                            pending = await consumer.collect(queue, stop)
                            if not pending:
                                await asyncio.sleep(0.2)
                                continue
                            for _, item in pending:
                                remaining.remove(item.event_id)
                            await consumer.flush(pending, stop)
                            assert all(message.processed for message, _ in pending)
                    assert await queue.get(fail=False, timeout=5) is None
                finally:
                    stop.set()

    async with admin_ch.open() as client:
        report = await client.query(
            "SELECT uniqExact(event_id) FROM analytics.domain_events FINAL "
            "WHERE event_id = {event_id:UUID}",
            parameters={"event_id": event.event_id},
        )
        assert report.result_rows == [(1,)]
        if sustained:
            for item in extra:
                projected = await client.query(
                    "SELECT uniqExact(event_id) FROM analytics.domain_events FINAL "
                    "WHERE event_id = {event_id:UUID}",
                    parameters={"event_id": item.event_id},
                )
                assert projected.result_rows == [(1,)]
