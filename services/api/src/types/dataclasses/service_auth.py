from dataclasses import dataclass, field
from uuid import UUID

from .registry import ServiceIdentity


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceCredential:
    identity: ServiceIdentity
    enabled: bool
    bootstrap_hash: str | None = field(repr=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceSession:
    service_id: UUID
    session_id: UUID
    auth_version: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceTokenPair:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_in: int
    refresh_expires_in: int
    session: ServiceSession


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvisionedService:
    identity: ServiceIdentity
    bootstrap_secret: str = field(repr=False)
