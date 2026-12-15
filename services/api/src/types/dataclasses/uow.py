from dataclasses import dataclass

from ..protocols.generation import GenerationRepositoryProtocol
from ..protocols.repositories import (
    APIKeyRepositoryProtocol,
    GenerationChargeRepositoryProtocol,
    HoldRepositoryProtocol,
    LedgerRepositoryProtocol,
    ProviderAccountRepositoryProtocol,
    SubscriptionRepositoryProtocol,
    UserRepositoryProtocol,
    WalletRepositoryProtocol,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitOfWork:
    api_keys: APIKeyRepositoryProtocol
    users: UserRepositoryProtocol
    wallets: WalletRepositoryProtocol
    subscriptions: SubscriptionRepositoryProtocol
    provider_accounts: ProviderAccountRepositoryProtocol
    ledger: LedgerRepositoryProtocol
    holds: HoldRepositoryProtocol
    generation_charges: GenerationChargeRepositoryProtocol
    generations: GenerationRepositoryProtocol
