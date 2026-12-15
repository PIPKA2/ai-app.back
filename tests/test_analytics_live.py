"""Opt-in real broker + ClickHouse test against a fresh disposable stack."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import ClickHouseOptions, RabbitMQOptions
from ai_infra.analytics_ingest import QUEUE, AnalyticsConsumer, AnalyticsWriter
from ai_infra.analytics_provision import QUARANTINE
from ai_infra.analytics_provision import provision as provision_analytics
from ai_infra.analytics_queries import TERMINAL_COUNTS
from ai_infra.clickhouse_migrate import apply
from ai_infra.rabbitmq_topology import provision
from ai_rabbitmq.connection import RabbitMQConnection
from ai_rabbitmq.publisher import RabbitMQPublisher
from ai_types.dtos.v1.analytics import GenerationEvent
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
        ][0] == 4
        await client.command("SYSTEM STOP MERGES analytics.domain_events")
        # Test-only user and password, created by the isolated workflow.
        await client.command("GRANT INSERT ON analytics.domain_events TO fixture_writer")
    try:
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
        body = event.model_dump_json(exclude_none=True).encode()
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
                    for _ in range(2):
                        await sender.publish(
                            message_id=event.event_id,
                            routing_key=event.event_type,
                            body=body,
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
