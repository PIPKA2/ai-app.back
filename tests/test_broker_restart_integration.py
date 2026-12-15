"""Confirmed and unacknowledged deliveries survive a disposable broker restart."""

import asyncio
import os
import subprocess
from urllib.parse import urlsplit
from uuid import uuid4

import aio_pika
import pytest
from ai_rabbitmq.publisher import RabbitMQPublisher


async def connect_after_restart(url):
    async with asyncio.timeout(90):
        while True:
            try:
                return await aio_pika.connect(url, timeout=3)
            except (aio_pika.exceptions.AMQPConnectionError, OSError, TimeoutError):
                await asyncio.sleep(1)


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("TEST_M2_BROKER_RESTART") != "disposable"
    or not os.getenv("TEST_OUTBOX_AMQP_URL"),
    reason="requires dedicated disposable m2-rabbit CI container",
)
async def test_confirmed_and_unacked_deliveries_survive_broker_restart():
    url = os.environ["TEST_OUTBOX_AMQP_URL"]
    origin = urlsplit(url)
    assert origin.hostname == "127.0.0.1" and origin.port == 5672
    name = f"m2.restart.{uuid4().hex}"
    first, second = uuid4(), uuid4()
    bodies = {str(first): b'{"sequence":1}', str(second): b'{"sequence":2}'}

    connection = await aio_pika.connect(url, timeout=5)
    try:
        async with connection.channel(
            publisher_confirms=True, on_return_raises=True
        ) as channel:
            exchange = await channel.declare_exchange(name, durable=True)
            queue = await channel.declare_queue(
                name, durable=True, arguments={"x-queue-type": "quorum"}
            )
            await queue.bind(exchange, routing_key=name)
            publisher = RabbitMQPublisher(exchange=exchange)
            for message_id in (first, second):
                await publisher.publish(
                    message_id=message_id,
                    routing_key=name,
                    body=bodies[str(message_id)],
                )

            held = await queue.get(timeout=5)
            assert held.message_id == str(first)
            assert held.body == bodies[str(first)]
            # Leave this delivery unacknowledged across the real broker restart.
            # The second confirmed message remains queued.
            await asyncio.to_thread(
                subprocess.run,
                ["docker", "restart", "-t", "10", "m2-rabbit"],
                check=True,
                capture_output=True,
                timeout=60,
            )
    finally:
        if not connection.is_closed:
            await connection.close()

    restored = await connect_after_restart(url)
    try:
        async with restored.channel() as channel:
            queue = await channel.get_queue(name, ensure=True)
            recovered = {}
            async with asyncio.timeout(30):
                while len(recovered) < 2:
                    message = await queue.get(fail=False, timeout=5)
                    if message is None:
                        await asyncio.sleep(0.2)
                        continue
                    assert message.message_id not in recovered
                    recovered[message.message_id] = message.body
                    await message.ack()
            assert recovered == bodies
            assert await queue.get(fail=False, timeout=5) is None
            # Quorum queues do not support conditional deletion. The random
            # test-only queue was just verified empty and has no other clients.
            await queue.delete(if_unused=False, if_empty=False)
            exchange = await channel.get_exchange(name, ensure=True)
            await exchange.delete(if_unused=True)
    finally:
        await restored.close()
