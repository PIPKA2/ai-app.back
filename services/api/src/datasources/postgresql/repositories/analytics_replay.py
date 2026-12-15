from datetime import datetime

from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.outbox import OutboxUnavailable
from ....types.dataclasses.analytics_replay import ReplayCursor
from ....types.dataclasses.outbox import OutboxMessage
from .. import queries


class AnalyticsReplayRepository:
    def __init__(
        self, *, sessions: PostgreSQLSessionFactory, legacy_ledger: bool = False
    ) -> None:
        self._sessions = sessions
        self._query = (
            queries.LEGACY_LEDGER_REPLAY_PAGE if legacy_ledger else queries.ANALYTICS_REPLAY_PAGE
        )

    async def page(
        self, *, start: datetime, end: datetime, after: ReplayCursor | None, limit: int
    ) -> tuple[OutboxMessage, ...]:
        if not 1 <= limit <= 200:
            raise ValueError("Invalid replay page size")
        try:
            async with self._sessions.transaction() as session:
                await session.execute(queries.ANALYTICS_REPLAY_READ_ONLY)
                rows = (
                    (
                        await session.execute(
                            self._query,
                            {
                                "start_at": start,
                                "end_at": end,
                                "after_at": after.created_at if after else None,
                                "after_id": after.id if after else None,
                                "limit": limit,
                            },
                        )
                    )
                    .mappings()
                    .all()
                )
                return tuple(OutboxMessage(**dict(row)) for row in rows)
        except SQLAlchemyError:
            raise OutboxUnavailable() from None
