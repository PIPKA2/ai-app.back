"""Opt-in historical replay against isolated PostgreSQL and RabbitMQ."""

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ai_api.clients.outbox import ConfirmedOutboxPublisher
from ai_api.datasources.postgresql.repositories.analytics_replay import AnalyticsReplayRepository
from ai_api.services.analytics_replay import AnalyticsReplay
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_OUTBOX_DATABASE_URL") or not os.getenv("TEST_OUTBOX_AMQP_URL"),
    reason="isolated PostgreSQL and RabbitMQ not configured",
)
async def test_published_history_replays_without_mutating_outbox():
    aio_pika = pytest.importorskip("aio_pika")
    engine = create_async_engine(os.environ["TEST_OUTBOX_DATABASE_URL"])
    at = datetime.now(UTC) - timedelta(hours=1)
    event_id, pending_id, command_id = uuid4(), uuid4(), uuid4()
    generation_id = uuid4()
    payload = {
        "event_id": str(event_id),
        "generation_id": str(generation_id),
        "schema_version": 1,
        "model_id": str(uuid4()),
        "operation": "text-to-video",
        "status": "queued",
        "state_version": 0,
    }
    try:
        async with engine.begin() as conn:
            assert (
                await conn.execute(text("SELECT count(*) FROM integration.outbox"))
            ).scalar_one() == 0
            for id_, exchange, published in (
                (event_id, "generation.events.v1", at),
                (pending_id, "generation.events.v1", None),
                (command_id, "generation.commands.v1", at),
            ):
                await conn.execute(
                    text("""
                        INSERT INTO integration.outbox
                            (id,event_type,aggregate_id,exchange_name,routing_key,payload,
                             created_at,published_at)
                        VALUES (:id,'generation.created',:aggregate,:exchange,
                                'generation.created',CAST(:payload AS jsonb),:at,:published)
                    """),
                    {
                        "id": id_,
                        "aggregate": generation_id,
                        "exchange": exchange,
                        "payload": json.dumps(payload),
                        "at": at,
                        "published": published,
                    },
                )
            before = (
                await conn.execute(text("SELECT * FROM integration.outbox ORDER BY id"))
            ).all()
        repository = AnalyticsReplayRepository(sessions=PostgreSQLSessionFactory(engine=engine))
        bounds = dict(start=at - timedelta(minutes=1), end=at + timedelta(minutes=1), limit=10)
        dry_run = await AnalyticsReplay(repository=repository, publisher=None).run(**bounds)
        assert (dry_run.inspected, dry_run.confirmed, dry_run.truncated) == (1, 0, False)
        connection = await aio_pika.connect(os.environ["TEST_OUTBOX_AMQP_URL"], timeout=5)
        async with connection, connection.channel(
            publisher_confirms=True, on_return_raises=True
        ) as channel:
            exchange = await channel.declare_exchange(
                "generation.events.v1", aio_pika.ExchangeType.TOPIC, durable=True
            )
            queue = await channel.declare_queue(exclusive=True, auto_delete=True)
            try:
                await queue.bind(exchange, routing_key="generation.#")
                service = AnalyticsReplay(
                    repository=repository, publisher=ConfirmedOutboxPublisher(channel=channel)
                )
                bodies = []
                for _ in range(2):
                    result = await service.run(**bounds)
                    assert (result.inspected, result.confirmed, result.truncated) == (1, 1, False)
                    delivery = await queue.get(timeout=5, fail=True)
                    assert delivery.message_id == str(event_id)
                    bodies.append(delivery.body)
                    await delivery.ack()
                assert bodies[0] == bodies[1]
                assert datetime.fromisoformat(json.loads(bodies[0])["occurred_at"]) == at
                assert await queue.get(fail=False, timeout=5) is None
            finally:
                await queue.delete(if_unused=False, if_empty=False)
                await exchange.delete(if_unused=False)
        async with engine.connect() as conn:
            assert (
                await conn.execute(text("SELECT * FROM integration.outbox ORDER BY id"))
            ).all() == before
    finally:
        try:
            async with engine.begin() as conn:
                for id_ in (event_id, pending_id, command_id):
                    await conn.execute(
                        text("DELETE FROM integration.outbox WHERE id=:id"), {"id": id_}
                    )
        finally:
            await engine.dispose()
