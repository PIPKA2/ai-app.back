from dataclasses import dataclass
from ..protocols.generation import GenerationRepositoryProtocol
from ..protocols.repositories import (APIKeyRepositoryProtocol, UserRepositoryProtocol, WalletRepositoryProtocol, SubscriptionRepositoryProtocol, ProviderAccountRepositoryProtocol, LedgerRepositoryProtocol, HoldRepositoryProtocol, GenerationChargeRepositoryProtocol)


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
