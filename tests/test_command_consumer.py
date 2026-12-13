import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import SecretStr

from ai_provider_sdk.consumer import CommandConsumer
from ai_provider_sdk.rabbit import create_command_broker
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from ai_types.enums.claims import ClaimDisposition


def command() -> SubmitCommand:
    generation_id = uuid4()
    return SubmitCommand(schema_version=1, message_id=uuid4(), type='attempt.submit',
        occurred_at=datetime.now(UTC), correlation_id=generation_id, generation_id=generation_id,
        attempt_id=uuid4(), provider='mock', account_id=uuid4(), fence=1,
        payload=SubmitPayload(operation='text-to-video', external_model_id='fixture',
                              payload={'prompt': 'fixture'}))


class Delivery:
    def __init__(self, cmd):
        self.body = cmd.model_dump_json().encode()
        self.message_id = str(cmd.message_id)
        self.exchange = 'generation.commands.v1'
        self.routing_key = 'generation.mock.v1'
        self.events = []

    async def ack(self):
        self.events.append('ack')

    async def nack(self, *, requeue):
        self.events.append(('nack', requeue))

    async def reject(self, *, requeue):
        self.events.append(('reject', requeue))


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
    return SimpleNamespace(ready=ready, lease=SimpleNamespace(provider='mock', instance_id=uuid4()))


@pytest.mark.asyncio
@pytest.mark.parametrize('disposition, expected', [
    (ClaimDisposition.CLAIMED, 'ack'), (ClaimDisposition.DUPLICATE, 'ack'),
    (ClaimDisposition.RETRY, ('nack', True)), (ClaimDisposition.REJECT, ('reject', False)),
    ('claimed', ('nack', True)), (RuntimeError('hidden'), ('nack', True)),
])
async def test_manual_disposition(disposition, expected):
    cmd, worker, handler = command(), runtime(), Handler(disposition)
    delivery = Delivery(cmd)
    await CommandConsumer(provider='mock', runtime=worker, handler=handler).consume(delivery)
    assert delivery.events == [expected]
    assert handler.calls == [(cmd, worker.lease.instance_id)]


@pytest.mark.asyncio
@pytest.mark.parametrize('field, value', [
    ('body', b'{'), ('body', b'x' * (128 * 1024 + 1)), ('message_id', 'other'),
    ('exchange', 'other'), ('routing_key', 'generation.pika.v1'),
])
async def test_bad_envelope_never_reaches_control(field, value):
    delivery, handler = Delivery(command()), Handler(ClaimDisposition.CLAIMED)
    setattr(delivery, field, value)
    await CommandConsumer(provider='mock', runtime=runtime(), handler=handler).consume(delivery)
    assert delivery.events == [('reject', False)]
    assert not handler.calls


@pytest.mark.asyncio
async def test_worker_not_ready_or_cancelled_never_acknowledges():
    delivery, handler = Delivery(command()), Handler(ClaimDisposition.CLAIMED)
    await CommandConsumer(provider='mock', runtime=runtime(False), handler=handler).consume(delivery)
    assert delivery.events == [('nack', True)] and not handler.calls
    delivery = Delivery(command())
    with pytest.raises(asyncio.CancelledError):
        await CommandConsumer(provider='mock', runtime=runtime(),
                              handler=Handler(asyncio.CancelledError())).consume(delivery)
    assert not delivery.events


def test_faststream_broker_factory_import_and_registration():
    pytest.importorskip('faststream.rabbit')
    consumer = CommandConsumer(provider='mock', runtime=runtime(), handler=Handler(ClaimDisposition.CLAIMED))
    broker = create_command_broker(url=SecretStr('amqp://guest:guest@localhost:5672/'), consumer=consumer)
    assert broker is not None
    assert consumer.queue_name == 'generation.mock.v1'
