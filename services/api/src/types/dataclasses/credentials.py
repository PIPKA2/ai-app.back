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
