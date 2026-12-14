import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RuntimeJob:
    name: str
    operation: Callable[[], Awaitable[object]]
    interval: float

    def __post_init__(self) -> None:
        if not isfinite(self.interval) or self.interval <= 0:
            raise ValueError("Runtime interval must be finite and positive")


class ControlRuntime:
    """Supervise bounded batches; unexpected failures stop the entire process."""

    def __init__(self, *, jobs: tuple[RuntimeJob, ...]) -> None:
        if not jobs or len({job.name for job in jobs}) != len(jobs):
            raise ValueError("Runtime jobs must be nonempty and uniquely named")
        self._jobs = jobs

    async def _loop(self, job: RuntimeJob, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await job.operation()
            except Exception:
                # Do not hide financial invariants or log connection secrets.
                logger.error("Control runtime job failed: %s", job.name)
                raise
            try:
                await asyncio.wait_for(stop.wait(), timeout=job.interval)
            except TimeoutError:
                continue

    async def run(self, *, stop: asyncio.Event) -> None:
        if stop.is_set():
            return
        async with asyncio.TaskGroup() as group:
            for job in self._jobs:
                group.create_task(self._loop(job, stop), name=job.name)
