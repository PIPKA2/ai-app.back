from datetime import UTC, datetime

from pydantic import BaseModel, ValidationError

from ..errors.analytics import AnalyticsReportTooLarge, AnalyticsUnavailable
from ..errors.identity import PermissionDenied
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dtos.analytics import AnalyticsReport, ReportWindow
from ..types.enums.analytics import ReportKind
from ..types.protocols.analytics import AnalyticsReader


class AnalyticsService:
    def __init__(self, *, reader: AnalyticsReader | None) -> None:
        self._reader = reader

    async def report[T: BaseModel](
        self, *, actor: AuthenticatedUser, kind: ReportKind, window: ReportWindow, row: type[T]
    ) -> AnalyticsReport[T]:
        if actor.user.role != "admin":
            raise PermissionDenied()
        if self._reader is None:
            raise AnalyticsUnavailable()
        start, end = window.start.astimezone(UTC), window.end.astimezone(UTC)
        as_of = datetime.now(UTC)
        rows = await self._reader.read(
            kind=kind, start=start, end=end, limit=window.limit + 1
        )
        if len(rows) > window.limit:
            raise AnalyticsReportTooLarge()
        try:
            items = [row.model_validate(item) for item in rows]
        except ValidationError:
            raise AnalyticsUnavailable() from None
        return AnalyticsReport(start=start, end=end, as_of=as_of, items=items)
