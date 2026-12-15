from dataclasses import dataclass, field
from uuid import UUID

from ..enums.credential_broker import CredentialPhase
from .credentials import EncryptedCredential, ProviderSecrets


@dataclass(frozen=True, slots=True, kw_only=True)
class CredentialClaim:
    attempt_id: UUID
    instance_id: UUID
    fence: int
    phase: CredentialPhase

    def __post_init__(self) -> None:
        if type(self.fence) is not int or not 1 <= self.fence <= 2**63 - 1:
            raise ValueError("Invalid claim fence")
        if not isinstance(self.phase, CredentialPhase):
            raise ValueError("Invalid credential phase")


@dataclass(frozen=True, slots=True, kw_only=True)
class BoundCredential:
    envelope: EncryptedCredential = field(repr=False)
    manifest_version: int
    manifest_digest: str


@dataclass(frozen=True, slots=True, kw_only=True)
class CredentialGrant:
    account_id: UUID
    credential_version: int
    secrets: ProviderSecrets = field(repr=False)
