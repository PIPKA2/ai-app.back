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
    return WorkerSupervisor(
        runtime=runtime,
        polling=Mock(run_once=poll),
        media=Mock(run_and_stage_once=media),
        interval=0.001,
        error_interval=0.001,
    )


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

    await asyncio.wait_for(
        build(runtime, AsyncMock(side_effect=poll), AsyncMock()).run(stop=stop), 1
    )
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


class Broker:
    def __init__(self, runtime, *, fail_start=False, fail_stop=False):
        self.runtime = runtime
        self.fail_start = fail_start
        self.fail_stop = fail_stop

    async def start(self):
        assert not self.runtime.ready
        self.runtime.events.append("broker-start")
        if self.fail_start:
            raise RuntimeError("startup failed")

    async def stop(self):
        assert not self.runtime.ready
        self.runtime.events.append("broker-stop")
        if self.fail_stop:
            raise RuntimeError("shutdown failed")


@pytest.mark.asyncio
async def test_broker_lifecycle():
    runtime = Runtime()
    stop = asyncio.Event()

    async def poll():
        assert runtime.ready
        assert "broker-start" in runtime.events
        stop.set()

    supervisor = WorkerSupervisor(
        runtime=runtime,
        polling=Mock(run_once=AsyncMock(side_effect=poll)),
        media=Mock(run_and_stage_once=AsyncMock()),
        broker=Broker(runtime),
    )
    await asyncio.wait_for(supervisor.run(stop=stop), 1)
    assert runtime.events == ["open", "broker-start", "drain", "broker-stop", "close"]


@pytest.mark.asyncio
async def test_partial_broker_start_failure_cleans_up():
    runtime = Runtime()
    poll = AsyncMock()
    supervisor = WorkerSupervisor(
        runtime=runtime,
        polling=Mock(run_once=poll),
        media=Mock(run_and_stage_once=AsyncMock()),
        broker=Broker(runtime, fail_start=True),
    )
    with pytest.raises(RuntimeError, match="startup failed"):
        await supervisor.run(stop=asyncio.Event())
    assert runtime.events == ["open", "broker-start", "broker-stop", "close"]
    poll.assert_not_awaited()


@pytest.mark.asyncio
async def test_broker_stop_failure_still_closes_runtime():
    runtime = Runtime()
    stop = asyncio.Event()

    async def poll():
        stop.set()

    supervisor = WorkerSupervisor(
        runtime=runtime,
        polling=Mock(run_once=AsyncMock(side_effect=poll)),
        media=Mock(run_and_stage_once=AsyncMock()),
        broker=Broker(runtime, fail_stop=True),
    )
    with pytest.raises(RuntimeError, match="shutdown failed"):
        await supervisor.run(stop=stop)
    assert runtime.events[-1] == "close"
