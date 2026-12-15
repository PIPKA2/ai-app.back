import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from ai_api.clients.outbox import ConfirmedOutboxPublisher
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.outbox import OutboxRepository
from ai_api.errors.outbox import InvalidOutboxMessage, OutboxPublishFailed, OutboxUnavailable
from ai_api.services.outbox import OutboxRelay
from ai_api.types.dataclasses.outbox import OutboxLease, RelayResult
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.exc import SQLAlchemyError


@pytest.fixture
def lease():
    generation, message = uuid4(), uuid4()
    command = SubmitCommand(
        schema_version=1,
        message_id=message,
        type="attempt.submit",
        occurred_at=datetime.now(UTC),
        correlation_id=generation,
        generation_id=generation,
        attempt_id=uuid4(),
        provider="mock",
        account_id=uuid4(),
        fence=1,
        payload=SubmitPayload(
            operation="text-to-video", external_model_id="fixture", payload={"prompt": "fixture"}
        ),
    )
    return OutboxLease(
        id=message,
        aggregate_id=generation,
        event_type="attempt.submit",
        exchange_name="generation.commands.v1",
        routing_key="generation.mock.v1",
        payload=command.model_dump(mode="json"),
        lease_token=uuid4(),
        publish_attempts=1,
        created_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_confirm_after_publish_and_same_wire_id(lease):
    repo, publisher = AsyncMock(), AsyncMock()
    repo.claim.side_effect = [lease, None]
    repo.confirm.return_value = True

    async def publish(**kwargs):
        assert kwargs["lease"] == lease
        assert json.loads(kwargs["body"])["message_id"] == str(lease.id)
        repo.confirm.assert_not_awaited()

    publisher.publish.side_effect = publish
    result = await OutboxRelay(repository=repo, publisher=publisher).run_once()
    assert result == RelayResult(confirmed=1, deferred=0, lost=0)
    repo.confirm.assert_awaited_once_with(lease=lease)
    repo.defer.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [OutboxPublishFailed, TimeoutError])
async def test_unconfirmed_message_is_deferred(lease, failure):
    repo, publisher = AsyncMock(), AsyncMock()
    repo.claim.side_effect = [lease, None]
    repo.defer.return_value = True
    publisher.publish.side_effect = failure()
    assert await OutboxRelay(repository=repo, publisher=publisher).run_once() == RelayResult(
        confirmed=0, deferred=1, lost=0
    )
    repo.defer.assert_awaited_once_with(lease=lease, delay=2)
    repo.confirm.assert_not_awaited()


@pytest.mark.asyncio
async def test_ack_followed_by_db_failure_retries_same_message(lease):
    repo, publisher = AsyncMock(), AsyncMock()
    next_lease = replace(lease, lease_token=uuid4(), publish_attempts=2)
    repo.claim.side_effect = [lease, next_lease, None]
    repo.confirm.side_effect = [OutboxUnavailable(), True]
    service = OutboxRelay(repository=repo, publisher=publisher)
    with pytest.raises(OutboxUnavailable):
        await service.run_once()
    assert await service.run_once() == RelayResult(confirmed=1, deferred=0, lost=0)
    first, second = publisher.publish.await_args_list
    assert first.kwargs["body"] == second.kwargs["body"]
    assert first.kwargs["lease"].id == second.kwargs["lease"].id
    repo.defer.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("unconfirmed", [False, True])
async def test_lost_lease_is_not_counted_as_success(lease, unconfirmed):
    repo, publisher = AsyncMock(), AsyncMock()
    repo.claim.side_effect = [lease, None]
    repo.confirm.return_value = repo.defer.return_value = False
    if unconfirmed:
        publisher.publish.side_effect = OutboxPublishFailed()
    assert await OutboxRelay(repository=repo, publisher=publisher).run_once() == RelayResult(
        confirmed=0, deferred=0, lost=1
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["exchange", "routing", "message", "aggregate", "type"])
async def test_invalid_command_never_published(lease, mutation):
    changes = {
        "exchange": {"exchange_name": "other"},
        "routing": {"routing_key": "generation.other.v1"},
        "message": {"id": uuid4()},
        "aggregate": {"aggregate_id": uuid4()},
        "type": {"event_type": "other"},
    }
    bad = replace(lease, **changes[mutation])
    repo, publisher = AsyncMock(), AsyncMock()
    repo.claim.side_effect = [bad, None]
    repo.defer.return_value = True
    assert (await OutboxRelay(repository=repo, publisher=publisher).run_once()).deferred == 1
    publisher.publish.assert_not_awaited()
    repo.confirm.assert_not_awaited()


@pytest.mark.asyncio
async def test_event_and_batch_bound(lease):
    event = replace(
        lease,
        event_type="generation.created",
        exchange_name="generation.events.v1",
        routing_key="generation.created",
        payload={
            "event_id": str(lease.id),
            "generation_id": str(lease.aggregate_id),
            "schema_version": 1,
            "model_id": str(uuid4()),
            "operation": "text-to-video",
            "status": "queued",
            "state_version": 0,
        },
    )
    repo, publisher = AsyncMock(), AsyncMock()
    repo.claim.return_value = event
    repo.confirm.return_value = True
    assert (await OutboxRelay(repository=repo, publisher=publisher).run_once()).confirmed == 20
    assert repo.claim.await_count == 20
    assert OutboxRelay._delay(replace(lease, publish_attempts=2**31 - 1)) == 300


@pytest.mark.asyncio
async def test_cancellation_does_not_finalize(lease):
    repo, publisher = AsyncMock(), AsyncMock()
    repo.claim.return_value = lease
    publisher.publish.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await OutboxRelay(repository=repo, publisher=publisher).run_once()
    repo.defer.assert_not_awaited()
    repo.confirm.assert_not_awaited()


@pytest.mark.asyncio
async def test_repository_transaction_and_fencing(lease):
    from dataclasses import asdict

    session = AsyncMock()
    response = MagicMock()
    response.mappings.return_value.one_or_none.return_value = asdict(lease)
    response.scalar_one_or_none.return_value = lease.id
    session.execute.return_value = response
    history = []

    @asynccontextmanager
    async def transaction():
        history.append("begin")
        yield session
        history.append("commit")

    sessions = MagicMock()
    sessions.transaction.side_effect = transaction
    repo = OutboxRepository(sessions=sessions)
    assert await repo.claim() == lease
    assert await repo.confirm(lease=lease)
    assert await repo.defer(lease=lease, delay=5)
    assert history == ["begin", "commit"] * 3
    args = session.execute.await_args_list
    assert args[0].args[0] is queries.OUTBOX_CLAIM
    assert args[1].args[1] == {"id": lease.id, "token": lease.lease_token}
    assert args[2].args[1] == {"id": lease.id, "token": lease.lease_token, "delay": 5}
    response.scalar_one_or_none.return_value = None
    assert not await repo.confirm(lease=lease)
    session.execute.side_effect = SQLAlchemyError("fixture-secret")
    with pytest.raises(OutboxUnavailable) as exc:
        await repo.claim()
    assert "fixture-secret" not in str(exc.value)


def test_sql_lock_and_compare_and_set():
    claim = str(queries.OUTBOX_CLAIM.compile(dialect=dialect()))
    assert "FOR UPDATE SKIP LOCKED" in claim
    assert "lease_until <= clock_timestamp()" in claim
    for stmt in (queries.OUTBOX_CONFIRM, queries.OUTBOX_DEFER):
        sql = str(stmt.compile(dialect=dialect()))
        assert "lease_token = " in sql and "lease_until > clock_timestamp()" in sql
        assert "published_at IS NULL" in sql


@pytest.mark.asyncio
async def test_adapter_calls_confirmed_publisher_without_topology_mutation(lease):
    channel = AsyncMock()
    with patch("ai_api.clients.outbox.RabbitMQPublisher") as cls:
        cls.return_value.publish = AsyncMock()
        adapter = ConfirmedOutboxPublisher(channel=channel)
        await adapter.publish(lease=lease, body=b"{}")
        channel.get_exchange.assert_awaited_once_with(lease.exchange_name, ensure=False)
        cls.return_value.publish.assert_awaited_once_with(
            message_id=lease.id, routing_key=lease.routing_key, body=b"{}"
        )
        cls.return_value.publish.side_effect = RuntimeError("fixture-secret")
        with pytest.raises(OutboxPublishFailed) as exc:
            await adapter.publish(lease=lease, body=b"{}")
        assert "fixture-secret" not in str(exc.value)


@pytest.mark.asyncio
async def test_real_timeout_releases_for_retry(lease, monkeypatch, caplog):
    monkeypatch.setattr("ai_api.services.outbox.OUTBOX_PUBLISH_TIMEOUT", 0.01)
    repo, publisher = AsyncMock(), AsyncMock()
    repo.claim.side_effect = [lease, None]
    repo.defer.return_value = True

    async def hang(**kwargs):
        await asyncio.sleep(60)

    publisher.publish.side_effect = hang
    assert (await OutboxRelay(repository=repo, publisher=publisher).run_once()).deferred == 1
    assert str(lease.id) in caplog.text and "TimeoutError" in caplog.text
    assert "prompt" not in caplog.text
    repo.confirm.assert_not_awaited()


def test_relay_config_uses_no_redis_and_hides_password():
    from ai_api.config.outbox import OutboxConfig

    config = OutboxConfig(
        postgres_host="pg",
        postgres_db="test",
        postgres_core_user="core",
        postgres_core_password="fixture-pg",
        rabbitmq_host="mq",
        rabbitmq_user="relay",
        rabbitmq_password="fixture-mq",
        rabbitmq_ssl=True,
    )
    assert config.postgres.username == "core"
    assert config.rabbitmq.username == "relay" and config.rabbitmq.ssl
    assert "fixture-pg" not in repr(config) and "fixture-mq" not in repr(config)


def test_analytics_replay_uses_persisted_timestamp_and_allowlist(lease):
    event = replace(
        lease,
        event_type="generation.created",
        exchange_name="generation.events.v1",
        routing_key="generation.created",
        payload={
            "event_id": str(lease.id),
            "generation_id": str(lease.aggregate_id),
            "schema_version": 1,
            "model_id": str(uuid4()),
            "operation": "text-to-video",
            "status": "queued",
            "state_version": 0,
        },
    )
    body = OutboxRelay._body(event)
    assert body == OutboxRelay._body(replace(event, lease_token=uuid4(), publish_attempts=3))
    decoded = json.loads(body)
    assert datetime.fromisoformat(decoded["occurred_at"]) == lease.created_at
    assert decoded["event_type"] == event.event_type
    with pytest.raises(InvalidOutboxMessage):
        OutboxRelay._body(replace(event, created_at=None))
    with pytest.raises(InvalidOutboxMessage):
        OutboxRelay._body(replace(event, payload={**event.payload, "prompt": "private"}))


def test_terminal_v2_event_relay(lease):
    event = replace(
        lease,
        event_type="generation.completed",
        exchange_name="generation.events.v1",
        routing_key="generation.completed",
        payload={
            "event_id": str(lease.id),
            "generation_id": str(lease.aggregate_id),
            "attempt_id": str(uuid4()),
            "schema_version": 2,
            "status": "completed",
            "state_version": 6,
            "terminal": {
                "user_ref": str(uuid4()), "model_id": str(uuid4()),
                "provider_id": str(uuid4()), "account_id": str(uuid4()),
                "operation": "text-to-video", "quoted_credits": 30,
                "captured_credits": 30, "queue_latency_ms": 10,
                "duration_ms": 100, "attempt_duration_ms": 90,
            },
        },
    )
    body = OutboxRelay._body(event)
    assert json.loads(body)["terminal"]["captured_credits"] == 30
    assert body == OutboxRelay._body(replace(event, publish_attempts=2))
    with pytest.raises(InvalidOutboxMessage):
        OutboxRelay._body(replace(event, payload={**event.payload, "schema_version": 1}))
