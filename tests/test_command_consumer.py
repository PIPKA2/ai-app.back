import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from ai_provider_sdk.consumer import CommandConsumer
from ai_provider_sdk.rabbit import create_command_broker
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from ai_types.enums.claims import ClaimDisposition
from pydantic import SecretStr


def command() -> SubmitCommand:
    generation_id = uuid4()
    return SubmitCommand(
        schema_version=1,
        message_id=uuid4(),
        type="attempt.submit",
        occurred_at=datetime.now(UTC),
        correlation_id=generation_id,
        generation_id=generation_id,
        attempt_id=uuid4(),
        provider="mock",
        account_id=uuid4(),
        fence=1,
        payload=SubmitPayload(
            operation="text-to-video", external_model_id="fixture", payload={"prompt": "fixture"}
        ),
    )


class Delivery:
    def __init__(self, cmd):
        self.body = cmd.model_dump_json().encode()
        self.message_id = str(cmd.message_id)
        self.exchange = "generation.commands.v1"
        self.routing_key = "generation.mock.v1"
        self.events = []

    async def ack(self):
        self.events.append("ack")

    async def nack(self, *, requeue):
        self.events.append(("nack", requeue))

    async def reject(self, *, requeue):
        self.events.append(("reject", requeue))


class Handler:
    def __init__(self, disposition):
        self.disposition = disposition
        self.calls = []

    async def accept(self, *, command, instance_id):
        self.calls.append((command, instance_id))
        if isinstance(self.disposition, BaseException):
            raise self.disposition
        return self.disposition


def runtime(ready=True):
    return SimpleNamespace(ready=ready, lease=SimpleNamespace(provider="mock", instance_id=uuid4()))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "disposition, expected",
    [
        (ClaimDisposition.CLAIMED, "ack"),
        (ClaimDisposition.DUPLICATE, "ack"),
        (ClaimDisposition.RETRY, ("nack", True)),
        (ClaimDisposition.REJECT, ("reject", False)),
        ("claimed", ("nack", True)),
        (RuntimeError("hidden"), ("nack", True)),
    ],
)
async def test_manual_disposition(disposition, expected):
    cmd, worker, handler = command(), runtime(), Handler(disposition)
    delivery = Delivery(cmd)
    await CommandConsumer(provider="mock", runtime=worker, handler=handler).consume(delivery)
    assert delivery.events == [expected]
    assert handler.calls == [(cmd, worker.lease.instance_id)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field, value",
    [
        ("body", b"{"),
        ("body", b"x" * (128 * 1024 + 1)),
        ("message_id", "other"),
        ("exchange", "other"),
        ("routing_key", "generation.pika.v1"),
    ],
)
async def test_bad_envelope_never_reaches_control(field, value):
    delivery, handler = Delivery(command()), Handler(ClaimDisposition.CLAIMED)
    setattr(delivery, field, value)
    await CommandConsumer(provider="mock", runtime=runtime(), handler=handler).consume(delivery)
    assert delivery.events == [("reject", False)]
    assert not handler.calls


@pytest.mark.asyncio
async def test_worker_not_ready_or_cancelled_never_acknowledges():
    delivery, handler = Delivery(command()), Handler(ClaimDisposition.CLAIMED)
    await CommandConsumer(provider="mock", runtime=runtime(False), handler=handler).consume(
        delivery
    )
    assert delivery.events == [("nack", True)] and not handler.calls
    delivery = Delivery(command())
    with pytest.raises(asyncio.CancelledError):
        await CommandConsumer(
            provider="mock", runtime=runtime(), handler=Handler(asyncio.CancelledError())
        ).consume(delivery)
    assert not delivery.events


def test_faststream_broker_factory_import_and_registration():
    pytest.importorskip("faststream.rabbit")
    consumer = CommandConsumer(
        provider="mock", runtime=runtime(), handler=Handler(ClaimDisposition.CLAIMED)
    )
    broker = create_command_broker(
        url=SecretStr("amqp://guest:guest@localhost:5672/"), consumer=consumer
    )
    assert broker is not None
    assert consumer.queue_name == "generation.mock.v1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "disposition, count",
    [
        (ClaimDisposition.CLAIMED, 1),
        (ClaimDisposition.DUPLICATE, 0),
        (ClaimDisposition.RETRY, 0),
        (ClaimDisposition.REJECT, 0),
        (RuntimeError("claim unavailable"), 0),
    ],
)
async def test_submit_only_after_fresh_claim(disposition, count):
    cmd, worker = command(), runtime()
    delivery = Delivery(cmd)
    executor = Mock(execute=AsyncMock())
    consumer = CommandConsumer(
        provider="mock", runtime=worker, handler=Handler(disposition), executor=executor
    )
    await consumer.consume(delivery)
    assert executor.execute.await_count == count
    if count:
        executor.execute.assert_awaited_once_with(command=cmd, instance_id=worker.lease.instance_id)
        assert delivery.events == ["ack"]


@pytest.mark.asyncio
async def test_submit_failure_does_not_replay_paid_request():
    cmd, worker = command(), runtime()
    executor = Mock(execute=AsyncMock(side_effect=RuntimeError("private error")))
    handler = Handler(ClaimDisposition.CLAIMED)
    consumer = CommandConsumer(provider="mock", runtime=worker, handler=handler, executor=executor)
    first, second = Delivery(cmd), Delivery(cmd)
    await consumer.consume(first)
    handler.disposition = ClaimDisposition.DUPLICATE
    await consumer.consume(second)
    executor.execute.assert_awaited_once()
    assert first.events == second.events == ["ack"]


@pytest.mark.asyncio
async def test_cancelled_submit_does_not_ack():
    executor = Mock(execute=AsyncMock(side_effect=asyncio.CancelledError()))
    delivery = Delivery(command())
    consumer = CommandConsumer(
        provider="mock",
        runtime=runtime(),
        handler=Handler(ClaimDisposition.CLAIMED),
        executor=executor,
    )
    with pytest.raises(asyncio.CancelledError):
        await consumer.consume(delivery)
    assert delivery.events == []


@pytest.mark.asyncio
async def test_executor_timeout_is_recovered_by_durable_claim(monkeypatch):
    from ai_provider_sdk import consumer as module

    monkeypatch.setattr(module, "SUBMIT_EXECUTION_BUDGET", 0.01)
    cancelled = asyncio.Event()

    async def execute(**kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    delivery = Delivery(command())
    executor = Mock(execute=AsyncMock(side_effect=execute))
    consumer = CommandConsumer(
        provider="mock",
        runtime=runtime(),
        handler=Handler(ClaimDisposition.CLAIMED),
        executor=executor,
    )
    await asyncio.wait_for(consumer.consume(delivery), 1)
    assert cancelled.is_set()
    assert delivery.events == ["ack"]
