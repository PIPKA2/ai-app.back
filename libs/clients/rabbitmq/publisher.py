from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from aio_pika.abc import AbstractExchange


class PublishNotConfirmed(Exception):
    pass


class RabbitMQPublisher:
    def __init__(self, *, exchange: "AbstractExchange", timeout: float = 5) -> None:
        # The caller must open a channel with confirms and on_return_raises=True.
        self._exchange = exchange
        self._timeout = timeout

    async def publish(self, *, message_id: UUID, routing_key: str, body: bytes) -> None:
        from aio_pika import DeliveryMode, Message
        from pamqp.commands import Basic

        result = await self._exchange.publish(
            Message(
                body=body,
                message_id=str(message_id),
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
            ),
            routing_key=routing_key,
            mandatory=True,
            timeout=self._timeout,
        )
        if not isinstance(result, Basic.Ack):
            raise PublishNotConfirmed("Broker did not confirm publication")
