from dataclasses import dataclass
from datetime import datetime

from .credentials import EncryptedCredential


@dataclass(frozen=True, slots=True)
class HealthCandidate:
    credential: EncryptedCredential
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class HealthObservation:
    available: bool
    balance: int = 0
    unit: str = "MOCK_CREDIT"
    cooldown_seconds: int = 0

    def __post_init__(self) -> None:
        if type(self.balance) is not int or not 0 <= self.balance < 10**16:
            raise ValueError("Invalid account balance")
        if not 0 <= self.cooldown_seconds <= 300 or (self.available and self.cooldown_seconds):
            raise ValueError("Invalid cooldown")
        if self.unit != "MOCK_CREDIT":
            raise ValueError("Invalid mock balance unit")
