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

    def __post_init__(self) -> None:
        if type(self.balance) is not int or not 0 <= self.balance < 10**16:
            raise ValueError("Invalid account balance")
        if self.unit != "MOCK_CREDIT":
            raise ValueError("Invalid mock balance unit")
