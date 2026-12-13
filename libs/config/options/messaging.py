from pydantic import (
    Field,
    SecretStr,
)

from .base import BOptions


class RabbitMQOptions(BOptions):
    host: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)
    port: int = Field(default=5672, ge=1, le=65535)
    virtualhost: str = "/"
    ssl: bool = False
    timeout: float = Field(default=5.0, gt=0)
    prefetch_count: int = Field(default=4, ge=1)
