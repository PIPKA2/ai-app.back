from pydantic import (
    Field,
    SecretStr,
)

from .base import BOptions


class RedisOptions(BOptions):
    host: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)
    port: int = Field(default=6379, ge=1, le=65535)
    max_connections: int = Field(default=50, ge=1)
    timeout: float = Field(default=3.0, gt=0)
    ssl: bool = False
