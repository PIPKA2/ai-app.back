from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from ai_postgresql.session import PostgreSQLSessionFactory

from .datasources.postgresql.repositories import (
    UserRepository,
    WalletRepository,
)
from .datasources.postgresql.repositories.billing import (
    GenerationChargeRepository, HoldRepository, LedgerRepository,
)
from .datasources.postgresql.repositories.api_keys import APIKeyRepository
from .datasources.postgresql.repositories.providers import ProviderAccountRepository
from .datasources.postgresql.repositories.subscriptions import SubscriptionRepository
from .types.dataclasses.uow import UnitOfWork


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
                api_keys=APIKeyRepository(session=session),
                users=UserRepository(session=session),
                wallets=WalletRepository(session=session),
                ledger=LedgerRepository(session=session),
                holds=HoldRepository(session=session),
                generation_charges=GenerationChargeRepository(session=session),
                subscriptions=SubscriptionRepository(session=session),
                provider_accounts=ProviderAccountRepository(session=session),
            )
