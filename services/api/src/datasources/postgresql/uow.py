from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from .repositories import (
    UserRepository,
    WalletRepository,
)
from .repositories.billing import (
    GenerationChargeRepository, HoldRepository, LedgerRepository,
)
from .repositories.generation import GenerationRepository
from .repositories.api_keys import APIKeyRepository
from .repositories.providers import ProviderAccountRepository
from .repositories.subscriptions import SubscriptionRepository
from ...types.dataclasses.uow import UnitOfWork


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
                generations=GenerationRepository(session=session),
                subscriptions=SubscriptionRepository(session=session),
                provider_accounts=ProviderAccountRepository(session=session),
            )
