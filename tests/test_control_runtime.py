import asyncio
from unittest.mock import AsyncMock

import pytest
from ai_api.services.control_runtime import ControlRuntime, RuntimeJob


@pytest.mark.asyncio
async def test_jobs_run_independently_and_finish_on_stop():
    stop = asyncio.Event()
    entered = asyncio.Event()
    release = asyncio.Event()
    completed = asyncio.Event()

    async def slow():
        entered.set()
        await release.wait()
        completed.set()

    async def fast():
        await entered.wait()
        stop.set()
        release.set()

    runtime = ControlRuntime(
        jobs=(
            RuntimeJob("slow", slow, 3600),
            RuntimeJob("fast", fast, 3600),
        )
    )
    await asyncio.wait_for(runtime.run(stop=stop), 1)
    assert completed.is_set()


@pytest.mark.asyncio
async def test_failure_cancels_other_jobs():
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow():
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    async def fail():
        await entered.wait()
        raise RuntimeError("invariant")

    runtime = ControlRuntime(
        jobs=(
            RuntimeJob("slow", slow, 1),
            RuntimeJob("fail", fail, 1),
        )
    )
    with pytest.raises(ExceptionGroup) as error:
        await asyncio.wait_for(runtime.run(stop=asyncio.Event()), 1)
    assert isinstance(error.value.exceptions[0], RuntimeError)
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_preexisting_stop_prevents_work():
    stop = asyncio.Event()
    stop.set()
    operation = AsyncMock()
    await ControlRuntime(jobs=(RuntimeJob("job", operation, 1),)).run(stop=stop)
    operation.assert_not_awaited()


@pytest.mark.asyncio
async def test_stop_interrupts_idle_interval():
    stop = asyncio.Event()
    entered = asyncio.Event()

    async def operation():
        entered.set()

    task = asyncio.create_task(
        ControlRuntime(jobs=(RuntimeJob("job", operation, 3600),)).run(stop=stop)
    )
    await asyncio.wait_for(entered.wait(), 1)
    stop.set()
    await asyncio.wait_for(task, 1)


@pytest.mark.parametrize("interval", [0, -1, float("nan"), float("inf")])
def test_invalid_interval(interval):
    with pytest.raises(ValueError):
        RuntimeJob("job", AsyncMock(), interval)


def test_invalid_job_set():
    job = RuntimeJob("job", AsyncMock(), 1)
    for jobs in ((), (job, job)):
        with pytest.raises(ValueError):
            ControlRuntime(jobs=jobs)
