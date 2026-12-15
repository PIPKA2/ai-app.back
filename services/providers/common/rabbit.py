from typing import TYPE_CHECKING, cast

from pydantic import SecretStr

from .constants import COMMAND_GRACEFUL_TIMEOUT, COMMAND_PREFETCH
from .consumer import CommandConsumer
from .types.protocols import CommandDelivery

if TYPE_CHECKING:
    from faststream.rabbit import RabbitBroker


def create_command_broker(*, url: SecretStr, consumer: CommandConsumer) -> "RabbitBroker":
    """Create but do not start a dedicated FastStream worker broker.

    No implicit queue binding or upstream calls. Provision quorum queue, DLX,
    delivery limit and least-privilege ACL separately before starting it.
    """
    from faststream import AckPolicy
    from faststream.rabbit import RabbitBroker, RabbitQueue
    from faststream.rabbit.annotations import RabbitMessage
    from faststream.rabbit.schemas import Channel

    broker = RabbitBroker(
        url.get_secret_value(),
        default_channel=Channel(prefetch_count=COMMAND_PREFETCH),
        graceful_timeout=COMMAND_GRACEFUL_TIMEOUT,
        logger=None,
    )

    async def raw_decoder(message: RabbitMessage) -> bytes:
        # Decode and validate inside CommandConsumer, so bad JSON reaches the
        # explicit reject path instead of failing in framework deserialization.
        return message.raw_message.body

    @broker.subscriber(
        RabbitQueue(consumer.queue_name, declare=False, durable=True),
        ack_policy=AckPolicy.MANUAL,
        decoder=raw_decoder,
        no_reply=True,
    )
    async def on_command(message: RabbitMessage) -> None:
        await consumer.consume(cast(CommandDelivery, message.raw_message))

    return broker
