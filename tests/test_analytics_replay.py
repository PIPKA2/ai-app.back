import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from ai_api.errors.outbox import InvalidOutboxMessage, OutboxPublishFailed
from ai_api.services.analytics_replay import AnalyticsReplay
from ai_api.types.dataclasses.analytics_replay import ReplayCursor, ReplayResult
from ai_api.types.dataclasses.outbox import OutboxMessage


@pytest.fixture
def events():
    at = datetime.now(UTC) - timedelta(hours=1)
    result = []
    for i in range(1, 4):
        event_id, generation_id = UUID(int=i), uuid4()
        result.append(
            OutboxMessage(
                id=event_id,
                aggregate_id=generation_id,
                event_type="generation.created",
                exchange_name="generation.events.v1",
                routing_key="generation.created",
                created_at=at,
                payload={
                    "schema_version": 1,
                    "event_id": str(event_id),
                    "generation_id": str(generation_id),
                    "status": "queued",
                    "state_version": 0,
                    "operation": "text-to-video",
                    "model_id": str(uuid4()),
                },
            )
        )
    return tuple(result), at - timedelta(minutes=1), at + timedelta(minutes=1)


@pytest.mark.asyncio
async def test_dry_run_and_truncation(events):
    rows, start, end = events
    repository = AsyncMock()
    repository.page.return_value = rows
    result = await AnalyticsReplay(repository=repository, publisher=None).run(
        start=start, end=end, limit=2
    )
    assert result == ReplayResult(inspected=2, confirmed=0, truncated=True)


@pytest.mark.asyncio
async def test_replay_identity_cursor_and_repeat(events):
    rows, start, end = events
    repository, publisher = AsyncMock(), AsyncMock()
    service = AnalyticsReplay(repository=repository, publisher=publisher)
    for _ in range(2):
        repository.page.side_effect = [rows[:2], rows[2:], ()]
        assert await service.run(start=start, end=end, limit=3) == ReplayResult(
            inspected=3, confirmed=3, truncated=False
        )
        assert repository.page.await_args_list[-1].kwargs["after"] == ReplayCursor(
            created_at=rows[-1].created_at, id=rows[-1].id
        )
    first, second = publisher.publish.await_args_list[:3], publisher.publish.await_args_list[3:]
    assert first == second
    for message, call in zip(rows, first, strict=True):
        body = json.loads(call.kwargs["body"])
        assert body["event_id"] == str(message.id)
        assert datetime.fromisoformat(body["occurred_at"]) == message.created_at


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["command", "missing_time", "wrong_order"])
async def test_invalid_replay_never_publishes_invalid_row(events, mutation):
    rows, start, end = events
    repository, publisher = AsyncMock(), AsyncMock()
    if mutation == "command":
        rows = (replace(rows[0], exchange_name="generation.commands.v1"),)
    elif mutation == "missing_time":
        rows = (replace(rows[0], created_at=None),)
    else:
        rows = (rows[1], rows[0])
    repository.page.return_value = rows
    with pytest.raises(InvalidOutboxMessage):
        await AnalyticsReplay(repository=repository, publisher=publisher).run(
            start=start, end=end, limit=10
        )
    assert publisher.publish.await_count == (1 if mutation == "wrong_order" else 0)


@pytest.mark.asyncio
async def test_unconfirmed_publish_stops_without_advancing(events):
    rows, start, end = events
    repository, publisher = AsyncMock(), AsyncMock()
    repository.page.return_value = rows
    publisher.publish.side_effect = OutboxPublishFailed()
    with pytest.raises(OutboxPublishFailed):
        await AnalyticsReplay(repository=repository, publisher=publisher).run(
            start=start, end=end, limit=10
        )
    publisher.publish.assert_awaited_once()
    repository.page.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_window_rejected_before_read(events):
    _, start, end = events
    repository = AsyncMock()
    service = AnalyticsReplay(repository=repository, publisher=None)
    for bad_start, bad_end, limit in (
        (end, start, 1),
        (start.replace(tzinfo=None), end, 1),
        (start - timedelta(days=32), end, 1),
        (start, end, 0),
        (start, end, 10001),
    ):
        with pytest.raises(ValueError):
            await service.run(start=bad_start, end=bad_end, limit=limit)
    repository.page.assert_not_awaited()
