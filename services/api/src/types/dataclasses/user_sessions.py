from dataclasses import dataclass, field
from uuid import UUID

from ...config.constants import ACCESS_TTL, REFRESH_TTL, SESSION_TTL


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionPolicy:
    access_ttl: int = ACCESS_TTL
    refresh_ttl: int = REFRESH_TTL
    absolute_ttl: int = SESSION_TTL

    def __post_init__(self) -> None:
        if not 0 < self.access_ttl <= self.refresh_ttl <= self.absolute_ttl:
            raise ValueError("Invalid session TTL policy")


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionIdentity:
    user_id: UUID
    session_id: UUID
    auth_version: int


@dataclass(frozen=True, slots=True, kw_only=True)
class TokenPair:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_in: int
    refresh_expires_in: int
    identity: SessionIdentity
