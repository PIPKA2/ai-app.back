import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from ai_infra.analytics_ingest import AnalyticsConsumer, billing_row, decode, row
from ai_infra.analytics_provision import provision
from ai_infra.clickhouse_migrate import apply
from ai_types.dtos.v1.analytics import BillingEvent, ProviderCostEvent, ProviderHealthEvent


@pytest.fixture
def delivery():
    event = {
        "event_id": str(uuid4()),
        "generation_id": str(uuid4()),
        "model_id": str(uuid4()),
        "operation": "text-to-video",
        "event_type": "generation.created",
        "status": "queued",
        "occurred_at": "2026-12-15T20:00:00.123456Z",
        "schema_version": 1,
        "state_version": 0,
    }
    message = MagicMock()
    message.body = json.dumps(event).encode()
    message.content_type = "application/json"
    message.message_id = event["event_id"]
    message.exchange = "generation.events.v1"
    message.routing_key = event["event_type"]
    message.ack = AsyncMock()
    message.reject = AsyncMock()
    return message


def test_immutable_event_projection(delivery):
    event = decode(delivery)
    assert row(event) == row(decode(delivery))
    assert row(event)[3] == datetime(2026, 12, 15, 20, 0, 0, 123456, tzinfo=UTC)
    assert str(row(event)[0]) == delivery.message_id


@pytest.mark.parametrize(
    "mutation",
    [
        {"prompt": "secret"},
        {"email": "fixture@example.test"},
        {"occurred_at": None},
        {"schema_version": True},
        {"state_version": -1},
        {"status": "completed"},
    ],
)
def test_strict_schema_rejects_unexpected_fields(delivery, mutation):
    delivery.body = json.dumps({**json.loads(delivery.body), **mutation}).encode()
    with pytest.raises(ValueError):
        decode(delivery)


def test_message_identity_must_match(delivery):
    delivery.message_id = str(uuid4())
    with pytest.raises(ValueError):
        decode(delivery)


@pytest.mark.asyncio
async def test_ack_only_after_insert_and_retry_same_rows(delivery, monkeypatch):
    writer = AsyncMock()
    stop = asyncio.Event()
    attempts = []

    async def insert(events):
        delivery.ack.assert_not_awaited()
        attempts.append(events)
        if len(attempts) == 1:
            raise RuntimeError("fixture-secret")

    writer.insert.side_effect = insert

    async def no_wait(stop, seconds):
        pass

    monkeypatch.setattr("ai_infra.analytics_ingest.wait", no_wait)
    event = decode(delivery)
    await AnalyticsConsumer(writer=writer).flush([(delivery, event)], stop)
    assert attempts == [[event], [event]]
    delivery.ack.assert_awaited_once_with()
    delivery.reject.assert_not_awaited()


@pytest.mark.asyncio
async def test_shutdown_during_outage_does_not_ack(delivery):
    stop = asyncio.Event()
    writer = AsyncMock()

    async def insert(events):
        stop.set()
        raise RuntimeError("fixture outage")

    writer.insert.side_effect = insert
    await AnalyticsConsumer(writer=writer).flush([(delivery, decode(delivery))], stop)
    delivery.ack.assert_not_awaited()
    delivery.reject.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_message_quarantined_without_insert(delivery):
    delivery.body = b"invalid"
    queue = AsyncMock()
    queue.get.side_effect = [delivery, None]
    writer = AsyncMock()
    consumer = AnalyticsConsumer(writer=writer)
    assert await consumer.collect(queue, asyncio.Event()) == []
    delivery.reject.assert_awaited_once_with(requeue=False)
    delivery.ack.assert_not_awaited()
    writer.insert.assert_not_awaited()


@pytest.mark.asyncio
async def test_migration_ledger_detects_changed_file(tmp_path):
    import hashlib

    path = tmp_path / "0001_fixture.sql"
    path.write_text("CREATE TABLE IF NOT EXISTS fixture (id UInt64) ENGINE=Memory;")
    client = AsyncMock()
    client.query.return_value.result_rows = []
    await apply(client, tmp_path)
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    assert client.insert.await_args.args[1] == [[path.name, checksum]]
    client.insert.reset_mock()
    client.command.reset_mock()
    client.query.return_value.result_rows = [(path.name, checksum)]
    await apply(client, tmp_path)
    client.insert.assert_not_awaited()
    assert client.command.await_count == 1  # ledger DDL only
    path.write_text("SELECT 1")
    with pytest.raises(RuntimeError, match="diverged"):
        await apply(client, tmp_path)
    client.insert.assert_not_awaited()


def test_provision_scopes_consumer_and_preserves_existing_queue():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, request.content))
        if request.method == "GET":
            if "/users/" in request.url.path:
                return httpx.Response(200, json={"tags": []})
            return httpx.Response(200, json={"type": "quorum"})
        return httpx.Response(204)

    with httpx.Client(
        transport=httpx.MockTransport(handler), base_url="http://rabbitmq"
    ) as client:
        provision(client, vhost="/", consumer="analytics-reader", administrator="admin")
    assert not any(
        method == "PUT" and path.endswith("/generation.analytics.v1")
        for method, path, _ in calls
    )
    acl = json.loads(calls[-1][2])
    assert acl["read"] == r"^(generation\.analytics\.v1)$"
    assert acl["write"] == acl["configure"] == r"(?!)"


@pytest.mark.parametrize("kind", ["hold", "capture", "release", "adjustment", "refund", "topup"])
def test_billing_fact_is_typed_and_excludes_sensitive_metadata(delivery, kind):
    event = {
        "event_id": delivery.message_id,
        "event_type": "billing.ledger.recorded",
        "occurred_at": "2026-12-15T20:00:00.123456Z",
        "schema_version": 1,
        "wallet_id": str(uuid4()),
        "user_ref": str(uuid4()),
        "entry_type": kind,
        "unit": "CREDIT",
        "delta_available": 0,
        "delta_reserved": -30,
        "available_after": 70,
        "reserved_after": 0,
    }
    delivery.routing_key = event["event_type"]
    delivery.body = json.dumps(event).encode()
    fact = decode(delivery)
    assert isinstance(fact, BillingEvent)
    assert billing_row(fact)[9:13] == [0, -30, 70, 0]
    for forbidden in ("reason", "operation_key", "actor_id", "email", "token"):
        delivery.body = json.dumps({**event, forbidden: "private"}).encode()
        with pytest.raises(ValueError):
            decode(delivery)
    for invalid in (True, "30", 2**63):
        delivery.body = json.dumps({**event, "delta_reserved": invalid}).encode()
        with pytest.raises(ValueError):
            decode(delivery)


@pytest.fixture
def provider_payload(delivery):
    return {
        "schema_version": 1,
        "event_id": delivery.message_id,
        "occurred_at": "2026-12-15T20:00:00.123456Z",
        "provider_id": str(uuid4()),
        "account_id": str(uuid4()),
    }


def test_provider_cost_decimal_roundtrip(delivery, provider_payload):
    payload = {
        **provider_payload,
        "event_type": "provider.cost.recorded",
        "generation_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "amount": "0.00000001",
        "unit": "MOCK_CREDIT",
        "cost_kind": "estimate",
    }
    delivery.routing_key = payload["event_type"]
    delivery.body = json.dumps(payload).encode()
    fact = decode(delivery)
    assert isinstance(fact, ProviderCostEvent)
    assert fact.amount == Decimal("0.00000001")
    delivery.body = fact.model_dump_json().encode()
    assert decode(delivery) == fact
    for amount in (0.1, True, "NaN", "Infinity", "0.000000001", "-1", "10000000000000000"):
        delivery.body = json.dumps({**payload, "amount": amount}).encode()
        with pytest.raises(ValueError):
            decode(delivery)
    delivery.body = json.dumps(
        {**payload, "cost_kind": "adjustment", "amount": "-0.00000001"}
    ).encode()
    assert decode(delivery).amount == Decimal("-0.00000001")


def test_health_event_never_promotes_stale_balance(delivery, provider_payload):
    payload = {
        **provider_payload,
        "event_type": "provider.health.observed",
        "available": False,
        "cooldown_until": "2026-12-15T20:01:00Z",
    }
    delivery.routing_key = payload["event_type"]
    delivery.body = json.dumps(payload).encode()
    fact = decode(delivery)
    assert isinstance(fact, ProviderHealthEvent)
    assert fact.balance is None and fact.unit is None
    for mutation in (
        {"available": True},
        {"available": "false"},
        {"balance": "100"},
        {"unit": "MOCK_CREDIT"},
        {"credential_id": str(uuid4())},
    ):
        delivery.body = json.dumps({**payload, **mutation}).encode()
        with pytest.raises(ValueError):
            decode(delivery)


def test_version_two_terminal_facts_are_typed_and_sanitized(delivery):
    payload = json.loads(delivery.body)
    payload.update(
        schema_version=2, event_type="generation.completed", status="completed",
        state_version=5, attempt_id=str(uuid4()),
    )
    payload.pop("model_id", None)
    payload.pop("operation", None)
    payload["terminal"] = {
        "user_ref": str(uuid4()), "model_id": str(uuid4()),
        "provider_id": str(uuid4()), "account_id": str(uuid4()),
        "operation": "text-to-video", "quoted_credits": 30, "captured_credits": 30,
        "queue_latency_ms": 50, "duration_ms": 1500, "attempt_duration_ms": 1450,
    }
    delivery.routing_key = payload["event_type"]
    delivery.body = json.dumps(payload).encode()
    event = decode(delivery)
    assert row(event)[15:20] == [30, 30, 50, 1500, 1450]
    for mutation in ({"captured_credits": 31}, {"prompt": "private"}, {"duration_ms": -1}):
        bad = {**payload, "terminal": {**payload["terminal"], **mutation}}
        delivery.body = json.dumps(bad).encode()
        with pytest.raises(ValueError):
            decode(delivery)
    delivery.body = json.dumps({**payload, "schema_version": 1}).encode()
    with pytest.raises(ValueError):
        decode(delivery)
