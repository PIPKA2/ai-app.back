from dataclasses import dataclass, field
from uuid import UUID

from pydantic import SecretStr


@dataclass(frozen=True, slots=True, kw_only=True)
class CredentialScope:
    id: UUID
    account_id: UUID
    purpose: str
    auth_type: str
    version: int

    def __post_init__(self) -> None:
        if self.version <= 0 or not self.purpose or not self.auth_type:
            raise ValueError("Invalid credential scope")


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderSecrets:
    username: SecretStr | None = field(default=None, repr=False)
    password: SecretStr | None = field(default=None, repr=False)
    api_key: SecretStr | None = field(default=None, repr=False)
    client_id: SecretStr | None = field(default=None, repr=False)
    client_secret: SecretStr | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class EncryptedCredential:
    scope: CredentialScope
    ciphertext: bytes = field(repr=False)
    nonce: bytes = field(repr=False)
    wrapped_dek: bytes = field(repr=False)
    kek_id: str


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
