"""Opt-in: the actual FastStream subscriber must ACK a valid message, DLQ bad JSON."""

import asyncio
import os
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from ai_provider_sdk.consumer import CommandConsumer
from ai_provider_sdk.rabbit import create_command_broker
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from ai_types.enums.claims import ClaimDisposition
from pydantic import SecretStr


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_OUTBOX_AMQP_URL"), reason="isolated RabbitMQ vhost not configured"
)
async def test_faststream_real_manual_ack_and_dead_letter():
    aio_pika = pytest.importorskip("aio_pika")
    pytest.importorskip("faststream.rabbit")
    url = os.environ["TEST_OUTBOX_AMQP_URL"]
    provider = f"test-{uuid4().hex}"
    queue_name = f"generation.{provider}.v1"
    generation_id = uuid4()
    command = SubmitCommand(
        schema_version=1,
        message_id=uuid4(),
        type="attempt.submit",
        occurred_at=datetime.now(UTC),
        correlation_id=generation_id,
        generation_id=generation_id,
        attempt_id=uuid4(),
        provider=provider,
        account_id=uuid4(),
        fence=1,
        payload=SubmitPayload(
            operation="text-to-video", external_model_id="fixture", payload={"prompt": "fixture"}
        ),
    )
    seen = asyncio.Event()

    class Handler:
        async def accept(self, *, command, instance_id):
            seen.set()
            return ClaimDisposition.CLAIMED

    runtime = SimpleNamespace(
        ready=True, lease=SimpleNamespace(provider=provider, instance_id=uuid4())
    )
    consumer = CommandConsumer(provider=provider, runtime=runtime, handler=Handler())
    connection = await aio_pika.connect(url, timeout=5)
    async with connection:
        async with connection.channel(publisher_confirms=True) as channel:
            # Use the isolated test vhost only. Do not remove the shared command exchange.
            exchange = await channel.declare_exchange(
                "generation.commands.v1", aio_pika.ExchangeType.DIRECT, durable=True
            )
            dead = await channel.declare_queue(queue_name + ".dead", durable=True)
            queue = await channel.declare_queue(
                queue_name,
                durable=True,
                arguments={
                    "x-queue-type": "quorum",
                    "x-delivery-limit": 5,
                    "x-dead-letter-exchange": "",
                    "x-dead-letter-routing-key": dead.name,
                },
            )
            await queue.bind(exchange, routing_key=queue_name)
            broker = create_command_broker(url=SecretStr(url), consumer=consumer)
            try:
                await broker.start()
                await exchange.publish(
                    aio_pika.Message(
                        body=command.model_dump_json().encode(),
                        message_id=str(command.message_id),
                        content_type="application/json",
                    ),
                    routing_key=queue_name,
                )
                await asyncio.wait_for(seen.wait(), 5)
                await exchange.publish(
                    aio_pika.Message(
                        body=b"{", message_id=str(uuid4()), content_type="application/json"
                    ),
                    routing_key=queue_name,
                )
                async with asyncio.timeout(5):
                    while True:
                        rejected = await dead.get(fail=False)
                        if rejected is not None:
                            assert rejected.body == b"{"
                            await rejected.ack()
                            break
                        await asyncio.sleep(0.05)
                await broker.stop()
                # An unacknowledged valid command would reappear after broker.stop().
                assert await queue.get(fail=False) is None
            finally:
                await broker.stop()
                await queue.delete(if_unused=False, if_empty=False)
                await dead.delete(if_unused=False, if_empty=False)
