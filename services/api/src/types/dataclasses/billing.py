from dataclasses import dataclass
from uuid import UUID
from .wallet import WalletBalance


@dataclass(frozen=True, slots=True, kw_only=True)
class WalletSnapshot:
    id: UUID
    user_id: UUID
    unit: str
    balance: WalletBalance
    version: int
