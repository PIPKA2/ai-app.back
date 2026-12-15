from dataclasses import dataclass

from .user import UserAccount
from .user_sessions import SessionIdentity


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthenticatedUser:
    user: UserAccount
    session: SessionIdentity
