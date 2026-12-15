import asyncio
import logging
from collections.abc import Awaitable, Callable
from math import isfinite

from .errors import ControlConflict, ControlUnavailable, ProviderError, WorkerLeaseLost
from .media import MediaExecutor
from .polling import PollExecutor
from .runtime import WorkerRuntime
from .types.protocols import BrokerLifecycle

logger = logging.getLogger(__name__)


class WorkerSupervisor:
    """Own acquisition loops and an optional command broker."""

    def __init__(
        self,
        *,
        runtime: WorkerRuntime,
        polling: PollExecutor,
        media: MediaExecutor,
        interval: float = 1.0,
        error_interval: float = 5.0,
        broker: BrokerLifecycle | None = None,
    ) -> None:
        if not all(isfinite(value) and value > 0 for value in (interval, error_interval)):
            raise ValueError("Loop intervals must be finite and positive")
        self._runtime = runtime
        self._broker = broker
        self._polling = polling
        self._media = media
        self._interval = interval
        self._error_interval = error_interval

    async def _loop(self, name: str, operation: Callable[[], Awaitable[object]]) -> None:
        while True:
            self._runtime.require_ready()
            delay = self._interval
            try:
                await operation()
            except (ControlConflict, ControlUnavailable, ProviderError, TimeoutError):
                # Claims and fences own recovery. Never replay an operation
                # directly or log potentially sensitive exception details.
                logger.warning("Worker operation deferred: %s", name)
                delay = self._error_interval
            await asyncio.sleep(delay)

    async def run(self, *, stop: asyncio.Event) -> None:
        """Register, start transport, advertise readiness, then supervise work."""
        if stop.is_set():
            return
        async with self._runtime.open():
            try:
                if self._broker is not None:
                    await self._broker.start()
                if stop.is_set():
                    return
                await self._runtime.set_ready(True)
                await self._supervise(stop)
            finally:
                try:
                    if self._runtime.ready:
                        await self._runtime.begin_drain()
                finally:
                    if self._broker is not None:
                        await self._broker.stop()

    async def _supervise(self, stop: asyncio.Event) -> None:
        lost = asyncio.create_task(self._runtime.wait_lost())
        tasks = {
            asyncio.create_task(self._loop("poll", self._polling.run_once)),
            asyncio.create_task(self._loop("media", self._media.run_and_stage_once)),
            lost,
            asyncio.create_task(stop.wait()),
        }
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        for outcome in outcomes:
            if isinstance(outcome, BaseException) and not isinstance(
                outcome, asyncio.CancelledError
            ):
                raise outcome
        if not stop.is_set() or (lost.done() and not lost.cancelled()):
            raise WorkerLeaseLost()
