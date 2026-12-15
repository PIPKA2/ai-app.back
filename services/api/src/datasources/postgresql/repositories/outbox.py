from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import OUTBOX_LEASE_SECONDS
from ....errors.outbox import OutboxUnavailable
from ....types.dataclasses.outbox import OutboxLease
from .. import queries


class OutboxRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def claim(self) -> OutboxLease | None:
        try:
            async with self._sessions.transaction() as session:
                row = (
                    (
                        await session.execute(
                            queries.OUTBOX_CLAIM,
                            {
                                "token": uuid4(),
                                "lease_seconds": OUTBOX_LEASE_SECONDS,
                            },
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                return OutboxLease(**dict(row)) if row is not None else None
        except SQLAlchemyError:
            raise OutboxUnavailable() from None

    async def confirm(self, *, lease: OutboxLease) -> bool:
        try:
            async with self._sessions.transaction() as session:
                return (
                    await session.execute(
                        queries.OUTBOX_CONFIRM,
                        {
                            "id": lease.id,
                            "token": lease.lease_token,
                        },
                    )
                ).scalar_one_or_none() is not None
        except SQLAlchemyError:
            raise OutboxUnavailable() from None

    async def defer(self, *, lease: OutboxLease, delay: int) -> bool:
        try:
            async with self._sessions.transaction() as session:
                return (
                    await session.execute(
                        queries.OUTBOX_DEFER,
                        {
                            "id": lease.id,
                            "token": lease.lease_token,
                            "delay": delay,
                        },
                    )
                ).scalar_one_or_none() is not None
        except SQLAlchemyError:
            raise OutboxUnavailable() from None
