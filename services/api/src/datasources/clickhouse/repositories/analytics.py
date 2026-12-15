import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime

from ai_clickhouse.connection import ClickHouseConnection
from anyio import CapacityLimiter

from ....config.constants import ANALYTICS_QUERY_TIMEOUT
from ....errors.analytics import AnalyticsUnavailable
from ....types.enums.analytics import ReportKind
from ..queries import REPORT_QUERIES


class AnalyticsRepository:
    def __init__(
        self, *, connection: ClickHouseConnection, limiter: CapacityLimiter
    ) -> None:
        self._connection = connection
        self._limiter = limiter

    async def read(
        self, *, kind: ReportKind, start: datetime, end: datetime, limit: int
    ) -> list[Mapping[str, object]]:
        try:
            async with asyncio.timeout(ANALYTICS_QUERY_TIMEOUT), self._limiter:
                async with self._connection.open() as client:
                    result = await client.query(
                        REPORT_QUERIES[kind],
                        parameters={
                            "start": start.astimezone(UTC),
                            "end": end.astimezone(UTC),
                            "limit": limit,
                        },
                        settings={
                            "max_execution_time": 10,
                            "max_memory_usage": 268435456,
                            "max_threads": 2,
                            "readonly": 1,
                        },
                    )
                    return [
                        dict(zip(result.column_names, row, strict=True))
                        for row in result.result_rows
                    ]
        except Exception:
            raise AnalyticsUnavailable() from None
