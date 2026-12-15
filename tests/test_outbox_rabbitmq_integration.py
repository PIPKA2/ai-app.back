"""Opt-in broker confirm, persistent message and mandatory-return check."""

import os
from uuid import uuid4

import pytest
from ai_api.clients.outbox import ConfirmedOutboxPublisher
from ai_api.errors.outbox import OutboxPublishFailed
from ai_api.types.dataclasses.outbox import OutboxLease


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_OUTBOX_AMQP_URL"), reason="isolated RabbitMQ vhost not configured"
)
async def test_broker_confirm_and_unroutable_message():
    aio_pika = pytest.importorskip("aio_pika")
    connection = await aio_pika.connect(os.environ["TEST_OUTBOX_AMQP_URL"], timeout=5)
    exchange_name = f"test-outbox-{uuid4().hex}"
    async with connection:
        async with connection.channel(publisher_confirms=True, on_return_raises=True) as channel:
            exchange = await channel.declare_exchange(
                exchange_name, aio_pika.ExchangeType.DIRECT, durable=True
            )
            try:
                queue = await channel.declare_queue(exchange_name, durable=True)
                try:
                    await queue.bind(exchange, routing_key="fixture")
                    publisher = ConfirmedOutboxPublisher(channel=channel)
                    lease = OutboxLease(
                        id=uuid4(),
                        aggregate_id=uuid4(),
                        event_type="fixture",
                        exchange_name=exchange_name,
                        routing_key="fixture",
                        payload={},
                        lease_token=uuid4(),
                        publish_attempts=1,
                    )
                    await publisher.publish(lease=lease, body=b"{}")
                    delivery = await queue.get(timeout=5, fail=True)
                    assert delivery is not None
                    async with delivery.process(requeue=False):
                        assert delivery.message_id == str(lease.id)
                        assert delivery.body == b"{}"
                        assert delivery.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
                    from dataclasses import replace

                    with pytest.raises(OutboxPublishFailed):
                        await publisher.publish(
                            lease=replace(lease, routing_key="unbound"), body=b"{}"
                        )
                finally:
                    await queue.delete(if_unused=False, if_empty=False)
            finally:
                await exchange.delete(if_unused=False)
