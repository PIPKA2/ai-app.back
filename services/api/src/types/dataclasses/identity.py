from dataclasses import dataclass, field

from .user import UserAccount


@dataclass(frozen=True, slots=True, kw_only=True)
class LoginIdentity:
    user: UserAccount
    password_hash: str | None = field(repr=False)
