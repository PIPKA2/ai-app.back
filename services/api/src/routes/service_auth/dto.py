from uuid import UUID

from ai_types.interfaces import BModel
from pydantic import Field, SecretStr

from ...config.constants import SERVICE_REFRESH_PREFIX, TOKEN_LENGTH
from ...types.dataclasses.service_auth import ServiceTokenPair


class ExchangeRequest(BModel):
    service_id: UUID
    bootstrap_secret: SecretStr = Field(min_length=TOKEN_LENGTH, max_length=TOKEN_LENGTH)


class ServiceRefreshRequest(BModel):
    refresh_token: SecretStr = Field(
        min_length=TOKEN_LENGTH + len(SERVICE_REFRESH_PREFIX),
        max_length=TOKEN_LENGTH + len(SERVICE_REFRESH_PREFIX),
    )


class ServiceTokenResponse(BModel):
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    token_type: str = "Bearer"
    expires_in: int
    refresh_expires_in: int

    @classmethod
    def from_pair(cls, pair: ServiceTokenPair) -> "ServiceTokenResponse":
        return cls(
            access_token=pair.access_token,
            refresh_token=pair.refresh_token,
            expires_in=pair.expires_in,
            refresh_expires_in=pair.refresh_expires_in,
        )
