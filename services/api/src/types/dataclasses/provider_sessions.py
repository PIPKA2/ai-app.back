from dataclasses import dataclass
from uuid import UUID

from .credentials import IssuedTokenPair as IssuedTokenPair, RefreshGrant as RefreshGrant


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderSessionScope:
    provider_id: UUID
    account_id: UUID
    credential_version: int

    def __post_init__(self) -> None:
        if self.credential_version <= 0:
            raise ValueError("Invalid credential version")

    @property
    def prefix(self) -> str:
        return (
            f"auth:v1:provider:{self.provider_id}:"
            f"{self.account_id}:{self.credential_version}"
        )

