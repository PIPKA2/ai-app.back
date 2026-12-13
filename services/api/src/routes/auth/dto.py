from uuid import UUID

from pydantic import (
    EmailStr,
    Field,
    SecretStr,
)

from ai_types.interfaces import BModel

from ...domain.identity import UserAccount
from ...repositories.user_sessions import TokenPair


class AuthDTO(BModel):
    pass


class RegisterRequest(AuthDTO):
    email: EmailStr
    password: SecretStr = Field(min_length=12, max_length=256)


class LoginRequest(AuthDTO):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=256)


class RefreshRequest(AuthDTO):
    refresh_token: SecretStr = Field(min_length=43, max_length=43)


class UserResponse(AuthDTO):
    id: UUID
    email: str
    status: str
    role: str
    display_name: str | None = None

    @classmethod
    def from_domain(cls, user: UserAccount) -> "UserResponse":
        return cls(id=user.id, email=user.email, status=user.status,
                   role=user.role, display_name=user.display_name)


class TokenResponse(AuthDTO):
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    token_type: str = "Bearer"
    expires_in: int
    refresh_expires_in: int

    @classmethod
    def from_pair(cls, pair: TokenPair) -> "TokenResponse":
        return cls(access_token=pair.access_token, refresh_token=pair.refresh_token,
                   expires_in=pair.expires_in, refresh_expires_in=pair.refresh_expires_in)
