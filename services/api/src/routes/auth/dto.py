from datetime import datetime
from uuid import UUID

from ai_types.interfaces import BModel
from pydantic import (
    EmailStr,
    Field,
    SecretStr,
    field_validator,
)

from ...config.constants import API_KEY_DEFAULT_DAYS, API_KEY_MAX_DAYS, TOKEN_LENGTH
from ...types.dataclasses.api_keys import IssuedAPIKey
from ...types.dataclasses.user import UserAccount
from ...types.dataclasses.user_sessions import TokenPair
from ...types.enums.identity import UserScope


class AuthDTO(BModel):
    pass


class RegisterRequest(AuthDTO):
    email: EmailStr
    password: SecretStr = Field(min_length=12, max_length=256)


class LoginRequest(AuthDTO):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=256)


class RefreshRequest(AuthDTO):
    refresh_token: SecretStr = Field(min_length=TOKEN_LENGTH, max_length=TOKEN_LENGTH)


class UserResponse(AuthDTO):
    id: UUID
    email: str
    status: str
    role: str
    display_name: str | None = None

    @classmethod
    def from_domain(cls, user: UserAccount) -> "UserResponse":
        return cls(
            id=user.id,
            email=user.email,
            status=user.status,
            role=user.role,
            display_name=user.display_name,
        )


class TokenResponse(AuthDTO):
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    token_type: str = "Bearer"
    expires_in: int
    refresh_expires_in: int

    @classmethod
    def from_pair(cls, pair: TokenPair) -> "TokenResponse":
        return cls(
            access_token=pair.access_token,
            refresh_token=pair.refresh_token,
            expires_in=pair.expires_in,
            refresh_expires_in=pair.refresh_expires_in,
        )


class APIKeyRequest(AuthDTO):
    scopes: list[UserScope] = Field(min_length=1, max_length=len(UserScope))
    expires_in_days: int = Field(
        default=API_KEY_DEFAULT_DAYS, ge=1, le=API_KEY_MAX_DAYS, strict=True
    )

    @field_validator("scopes")
    @classmethod
    def distinct_scopes(cls, scopes: list[UserScope]) -> list[UserScope]:
        if len(set(scopes)) != len(scopes):
            raise ValueError("Duplicate scopes")
        return scopes


class APIKeyResponse(AuthDTO):
    id: UUID
    prefix: str
    scopes: list[UserScope]
    expires_at: datetime | None
    secret: str = Field(repr=False)

    @classmethod
    def from_issued(cls, issued: IssuedAPIKey) -> "APIKeyResponse":
        return cls(
            id=issued.key.id,
            prefix=issued.key.prefix,
            scopes=sorted(issued.key.scopes),
            expires_at=issued.key.expires_at,
            secret=issued.secret,
        )
