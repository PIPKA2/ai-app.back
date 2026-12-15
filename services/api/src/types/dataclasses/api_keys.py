from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from ...types.enums.identity import UserScope
from .user import UserAccount


@dataclass(frozen=True, slots=True, kw_only=True)
class APIKey:
    id: UUID
    user_id: UUID
    prefix: str
    scopes: frozenset[UserScope]
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuedAPIKey:
    key: APIKey
    secret: str = field(repr=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class UserPrincipal:
    user: UserAccount
    scopes: frozenset[UserScope]
    api_key_id: UUID | None = None
