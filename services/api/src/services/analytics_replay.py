import asyncio
from datetime import UTC, datetime, timedelta

from ..config.constants import OUTBOX_EVENT_EXCHANGE, OUTBOX_PUBLISH_TIMEOUT
from ..errors.outbox import InvalidOutboxMessage
from ..types.dataclasses.analytics_replay import ReplayCursor, ReplayResult
from ..types.protocols.analytics_replay import ReplayRepositoryProtocol
from ..types.protocols.outbox import OutboxPublisherProtocol
from .outbox import OutboxRelay

MAX_WINDOW = timedelta(days=31)
MAX_EVENTS = 10_000
PAGE_SIZE = 200


class AnalyticsReplay:
    def __init__(
        self, *, repository: ReplayRepositoryProtocol, publisher: OutboxPublisherProtocol | None
    ) -> None:
        self._repository = repository
        self._publisher = publisher

    async def run(self, *, start: datetime, end: datetime, limit: int) -> ReplayResult:
        if (
            start.utcoffset() is None
            or end.utcoffset() is None
            or not start < end <= datetime.now(UTC)
            or end - start > MAX_WINDOW
            or not 1 <= limit <= MAX_EVENTS
        ):
            raise ValueError("Invalid replay range or limit")
        cursor: ReplayCursor | None = None
        inspected = confirmed = 0
        while True:
            # One extra record detects truncation instead of claiming success.
            size = min(PAGE_SIZE, limit - inspected + 1)
            page = await self._repository.page(start=start, end=end, after=cursor, limit=size)
            if len(page) > size:
                raise InvalidOutboxMessage()
            if not page:
                return ReplayResult(inspected=inspected, confirmed=confirmed, truncated=False)
            for event in page:
                if inspected == limit:
                    return ReplayResult(inspected=inspected, confirmed=confirmed, truncated=True)
                if (
                    event.exchange_name != OUTBOX_EVENT_EXCHANGE
                    or event.created_at is None
                    or event.created_at.utcoffset() is None
                    or not start <= event.created_at < end
                    or (
                        cursor is not None
                        and (event.created_at, event.id) <= (cursor.created_at, cursor.id)
                    )
                ):
                    raise InvalidOutboxMessage()
                body = OutboxRelay._body(event)
                if self._publisher is not None:
                    async with asyncio.timeout(OUTBOX_PUBLISH_TIMEOUT):
                        await self._publisher.publish(lease=event, body=body)
                    confirmed += 1
                inspected += 1
                cursor = ReplayCursor(created_at=event.created_at, id=event.id)
