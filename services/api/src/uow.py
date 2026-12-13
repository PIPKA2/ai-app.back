from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from ai_postgresql.session import PostgreSQLSessionFactory

from .repositories import (
    UserRepository,
    WalletRepository,
)
from .repositories.billing import WalletRepositoryProtocol
from .repositories.identity import UserRepositoryProtocol


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitOfWork:
    users: UserRepositoryProtocol
    wallets: WalletRepositoryProtocol


class UnitOfWorkFactory:
    def __init__(
        self,
        *,
        sessions: PostgreSQLSessionFactory,
    ) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def open(self) -> AsyncIterator[UnitOfWork]:
        async with self._sessions.transaction() as session:
            yield UnitOfWork(
                users=UserRepository(session=session),
                wallets=WalletRepository(session=session),
            )
