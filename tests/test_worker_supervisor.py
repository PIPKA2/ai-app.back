import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

import pytest

from ai_provider_sdk.errors import ControlUnavailable, WorkerLeaseLost
from ai_provider_sdk.supervisor import WorkerSupervisor


class Runtime:
    def __init__(self):
        self.ready = False
        self.lost = asyncio.Event()
        self.events = []

    @asynccontextmanager
    async def open(self):
        self.events.append("open")
        try:
            yield self
        finally:
            self.ready = False
            self.events.append("close")

    async def set_ready(self, ready):
        self.ready = ready

    def require_ready(self):
        if not self.ready:
            raise WorkerLeaseLost()

    async def wait_lost(self):
        await self.lost.wait()

    async def begin_drain(self):
        self.ready = False
        self.events.append("drain")


def build(runtime, poll, media):
    return WorkerSupervisor(runtime=runtime, polling=Mock(run_once=poll),
                            media=Mock(run_and_stage_once=media),
                            interval=.001, error_interval=.001)


@pytest.mark.asyncio
async def test_stop_cancels_inflight_and_drains():
    runtime = Runtime()
    stop = asyncio.Event()
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def stage():
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    poll = AsyncMock()
    supervisor = build(runtime, poll, AsyncMock(side_effect=stage))
    task = asyncio.create_task(supervisor.run(stop=stop))
    await asyncio.wait_for(entered.wait(), 1)
    stop.set()
    await asyncio.wait_for(task, 1)
    assert cancelled.is_set()
    assert poll.await_count >= 1
    assert runtime.events == ["open", "drain", "close"]


@pytest.mark.asyncio
async def test_lost_lease_stops_both_loops():
    runtime = Runtime()
    entered = asyncio.Event()

    async def poll():
        entered.set()
        await asyncio.Event().wait()

    supervisor = build(runtime, AsyncMock(side_effect=poll), AsyncMock())
    task = asyncio.create_task(supervisor.run(stop=asyncio.Event()))
    await asyncio.wait_for(entered.wait(), 1)
    runtime.ready = False
    runtime.lost.set()
    with pytest.raises(WorkerLeaseLost):
        await asyncio.wait_for(task, 1)
    assert runtime.events == ["open", "close"]


@pytest.mark.asyncio
async def test_transient_error_reenters_claim_boundary():
    runtime = Runtime()
    stop = asyncio.Event()
    calls = 0

    async def poll():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ControlUnavailable()
        stop.set()

    await asyncio.wait_for(build(runtime, AsyncMock(side_effect=poll), AsyncMock())
                           .run(stop=stop), 1)
    assert calls == 2


@pytest.mark.asyncio
async def test_unexpected_error_escapes_and_closes_runtime():
    runtime = Runtime()
    supervisor = build(runtime, AsyncMock(side_effect=ValueError("bug")), AsyncMock())
    with pytest.raises(ValueError, match="bug"):
        await asyncio.wait_for(supervisor.run(stop=asyncio.Event()), 1)
    assert runtime.events == ["open", "drain", "close"]


@pytest.mark.asyncio
async def test_already_stopped_does_not_register():
    runtime = Runtime()
    stop = asyncio.Event()
    stop.set()
    poll = AsyncMock()
    await build(runtime, poll, AsyncMock()).run(stop=stop)
    assert runtime.events == []
    poll.assert_not_awaited()
