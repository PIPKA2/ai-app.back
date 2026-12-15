from collections.abc import Mapping
from datetime import datetime
from typing import Protocol

from ..enums.analytics import ReportKind


class AnalyticsReader(Protocol):
    async def read(
        self, *, kind: ReportKind, start: datetime, end: datetime, limit: int
    ) -> list[Mapping[str, object]]: ...
