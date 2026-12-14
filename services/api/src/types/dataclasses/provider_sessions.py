from dataclasses import dataclass, field
from pydantic import SecretStr
from uuid import UUID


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


@dataclass(frozen=True, slots=True, kw_only=True)
class RefreshGrant:
    owner: str = field(repr=False)
    token: SecretStr = field(repr=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuedTokenPair:
    access: SecretStr = field(repr=False)
    refresh: SecretStr = field(repr=False)
    access_ttl: int
    refresh_ttl: int

    def __post_init__(self) -> None:
        if not 1 <= self.access_ttl <= 86400 or not 1 <= self.refresh_ttl <= 2592000:
            raise ValueError("Invalid token expiry")
        if not self.access.get_secret_value() or not self.refresh.get_secret_value():
            raise ValueError("Empty token")
