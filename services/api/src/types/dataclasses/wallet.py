from __future__ import annotations

from dataclasses import dataclass, replace

from ...errors.billing import InsufficientCredits


@dataclass(frozen=True, slots=True)
class WalletBalance:
    available: int
    reserved: int = 0

    def __post_init__(self) -> None:
        if self.available < 0 or self.reserved < 0:
            raise ValueError("Negative balance")

    def reserve(self, amount: int) -> WalletBalance:
        if amount < 0:
            raise ValueError("Negative amount")
        if amount > self.available:
            raise InsufficientCredits
        return replace(self, available=self.available - amount, reserved=self.reserved + amount)

    def capture(self, amount: int) -> WalletBalance:
        self._check_reserved(amount)
        return replace(self, reserved=self.reserved - amount)

    def release(self, amount: int) -> WalletBalance:
        self._check_reserved(amount)
        return replace(self, available=self.available + amount, reserved=self.reserved - amount)

    def _check_reserved(self, amount: int) -> None:
        if not 0 <= amount <= self.reserved:
            raise ValueError("Invalid settlement amount")
