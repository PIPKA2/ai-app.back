from typing import Self

from pydantic import (
    Field,
    HttpUrl,
    model_validator,
)

from .base import BOptions


class HTTPTimeoutOptions(BOptions):
    connect: float = Field(default=5.0, gt=0)
    read: float = Field(default=30.0, gt=0)
    write: float = Field(default=30.0, gt=0)
    pool: float = Field(default=5.0, gt=0)


class HTTPLimitsOptions(BOptions):
    max_connections: int = Field(default=100, gt=0)
    max_keepalive_connections: int = Field(default=20, ge=0)
    keepalive_expiry: float = Field(default=5.0, gt=0)

    @model_validator(mode="after")
    def validate_connections(self) -> Self:
        if self.max_keepalive_connections > self.max_connections:
            raise ValueError("max_keepalive_connections must not exceed max_connections")

        return self


class HTTPOptions(BOptions):
    base_url: HttpUrl
    timeout: HTTPTimeoutOptions = Field(default_factory=HTTPTimeoutOptions)
    limits: HTTPLimitsOptions = Field(default_factory=HTTPLimitsOptions)
