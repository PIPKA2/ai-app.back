from ai_types.interfaces import BModel

from ...types.dataclasses.billing import WalletSnapshot


class BalanceResponse(BModel):
    unit: str
    available_balance: int
    reserved_balance: int
    total_balance: int

    @classmethod
    def from_snapshot(cls, wallet: WalletSnapshot) -> "BalanceResponse":
        return cls(
            unit=wallet.unit,
            available_balance=wallet.balance.available,
            reserved_balance=wallet.balance.reserved,
            total_balance=wallet.balance.available + wallet.balance.reserved,
        )
