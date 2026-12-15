from typing import Protocol

from ..dataclasses.outbox import OutboxLease, OutboxMessage


class OutboxRepositoryProtocol(Protocol):
    async def claim(self) -> OutboxLease | None: ...

    async def confirm(self, *, lease: OutboxLease) -> bool: ...

    async def defer(self, *, lease: OutboxLease, delay: int) -> bool: ...


class OutboxPublisherProtocol(Protocol):
    async def publish(self, *, lease: OutboxMessage, body: bytes) -> None: ...
