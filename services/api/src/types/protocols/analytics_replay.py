from datetime import datetime
from typing import Protocol

from ..dataclasses.analytics_replay import ReplayCursor
from ..dataclasses.outbox import OutboxMessage


class ReplayRepositoryProtocol(Protocol):
    async def page(
        self, *, start: datetime, end: datetime, after: ReplayCursor | None, limit: int
    ) -> tuple[OutboxMessage, ...]: ...
