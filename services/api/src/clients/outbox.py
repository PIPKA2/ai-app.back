from typing import TYPE_CHECKING

from ai_rabbitmq.publisher import RabbitMQPublisher

from ..config.constants import OUTBOX_PUBLISH_TIMEOUT
from ..errors.outbox import OutboxPublishFailed
from ..types.dataclasses.outbox import OutboxMessage

if TYPE_CHECKING:
    from aio_pika.abc import AbstractChannel


class ConfirmedOutboxPublisher:
    def __init__(self, *, channel: "AbstractChannel") -> None:
        self._channel = channel

    async def publish(self, *, lease: OutboxMessage, body: bytes) -> None:
        try:
            # Topology is provisioned by operators, not by the publisher.
            exchange = await self._channel.get_exchange(lease.exchange_name, ensure=False)
            publisher = RabbitMQPublisher(exchange=exchange, timeout=OUTBOX_PUBLISH_TIMEOUT)
            await publisher.publish(message_id=lease.id, routing_key=lease.routing_key, body=body)
        except Exception:
            # Driver errors can contain body/connection details. Treat every
            # ambiguous result as unconfirmed; cancellation still propagates.
            raise OutboxPublishFailed() from None
