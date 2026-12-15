import asyncio
import logging
import re

from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.enums.claims import ClaimDisposition

from .constants import (
    COMMAND_EXCHANGE,
    COMMAND_MAX_BODY_BYTES,
    CONTROL_TIMEOUT,
    SUBMIT_EXECUTION_BUDGET,
)
from .runtime import WorkerRuntime
from .types.protocols import CommandDelivery, DurableCommandHandler, SubmitExecution

logger = logging.getLogger(__name__)


class CommandConsumer:
    """Transport boundary with optional execution after a fresh durable claim.

    A positive disposition is a durable handoff, not a completed generation.
    The Control-side recovery loop must exist before enabling this consumer.
    """

    def __init__(
        self,
        *,
        provider: str,
        runtime: WorkerRuntime,
        handler: DurableCommandHandler,
        executor: SubmitExecution | None = None,
    ) -> None:
        if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", provider) is None:
            raise ValueError("Invalid provider")
        self._provider = provider
        self._runtime = runtime
        self._handler = handler
        self._executor = executor

    @property
    def queue_name(self) -> str:
        return f"generation.{self._provider}.v1"

    async def consume(self, delivery: CommandDelivery) -> None:
        try:
            if len(delivery.body) > COMMAND_MAX_BODY_BYTES:
                raise ValueError("Command too large")
            command = SubmitCommand.model_validate_json(delivery.body)
            if (
                command.provider != self._provider
                or command.correlation_id != command.generation_id
                or delivery.message_id != str(command.message_id)
                or delivery.exchange != COMMAND_EXCHANGE
                or delivery.routing_key != self.queue_name
            ):
                raise ValueError("Command envelope mismatch")
        except (ValueError, TypeError):
            await delivery.reject(requeue=False)
            return
        lease = self._runtime.lease
        if not self._runtime.ready or lease is None or lease.provider != self._provider:
            await delivery.nack(requeue=True)
            return
        try:
            async with asyncio.timeout(CONTROL_TIMEOUT):
                result = await self._handler.accept(command=command, instance_id=lease.instance_id)
        except Exception:
            # The response may have been lost after the DB commit. Redelivery
            # is resolved by the durable inbox, never by a second provider call.
            logger.warning("Command handoff unconfirmed: id=%s", command.message_id)
            await delivery.nack(requeue=True)
            return
        # No automatic ACK on malformed or undocumented handler return values.
        if result is ClaimDisposition.REJECT:
            await delivery.reject(requeue=False)
        elif result is ClaimDisposition.CLAIMED:
            if self._executor is not None:
                try:
                    async with asyncio.timeout(SUBMIT_EXECUTION_BUDGET):
                        await self._executor.execute(command=command, instance_id=lease.instance_id)
                except Exception:
                    # Durable ownership already exists. Recovery distinguishes
                    # reserved claims from ambiguous submit intents; do not
                    # replay a paid call or expose provider exception contents.
                    logger.warning("Claimed execution unconfirmed: id=%s", command.message_id)
            await delivery.ack()
        elif result is ClaimDisposition.DUPLICATE:
            await delivery.ack()
        else:
            await delivery.nack(requeue=True)
