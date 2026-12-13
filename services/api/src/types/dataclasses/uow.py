from dataclasses import dataclass
from ..protocols.repositories import (APIKeyRepositoryProtocol, UserRepositoryProtocol, WalletRepositoryProtocol, SubscriptionRepositoryProtocol, ProviderAccountRepositoryProtocol)


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitOfWork:
    api_keys: APIKeyRepositoryProtocol
    users: UserRepositoryProtocol
    wallets: WalletRepositoryProtocol
    subscriptions: SubscriptionRepositoryProtocol
    provider_accounts: ProviderAccountRepositoryProtocol
