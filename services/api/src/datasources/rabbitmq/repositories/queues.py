import asyncio
import re
from urllib.parse import quote

import httpx
from anyio import CapacityLimiter

from ....config.constants import QUEUE_MONITOR_ANALYTICS, QUEUE_MONITOR_TIMEOUT
from ....errors.support_admin import SupportReadUnavailable
from ....types.dtos.support_admin import QueueObservation


class QueueRepository:
    def __init__(
        self, *, client: httpx.AsyncClient, vhost: str, limiter: CapacityLimiter
    ) -> None:
        self._client = client
        self._vhost = quote(vhost, safe="")
        self._limiter = limiter

    async def _queue(self, name: str) -> QueueObservation:
        response = await self._client.get(f"/api/queues/{self._vhost}/{quote(name, safe='')}")
        if response.status_code == 404:
            return QueueObservation(name=name, provisioned=False)
        response.raise_for_status()
        data = response.json()
        # Management statistics may be absent during startup. Do not fabricate zero.
        counts = [data["messages_ready"], data["messages_unacknowledged"]]
        if any(type(value) is not int or value < 0 for value in counts):
            raise ValueError("Invalid queue statistics")
        return QueueObservation(
            name=name, provisioned=True,
            messages_ready=counts[0], messages_unacknowledged=counts[1],
        )

    async def observed(self, *, provider: str | None) -> list[QueueObservation]:
        names = [QUEUE_MONITOR_ANALYTICS, QUEUE_MONITOR_ANALYTICS + ".dead"]
        if provider is not None and provider != "analytics":
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", provider):
                raise ValueError("Invalid provider")
            queue = f"generation.{provider}.v1"
            names.extend((queue, queue + ".dead"))
        try:
            async with asyncio.timeout(QUEUE_MONITOR_TIMEOUT), self._limiter:
                return [await self._queue(name) for name in names]
        except Exception:
            raise SupportReadUnavailable() from None
