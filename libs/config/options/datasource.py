from pydantic import (
    Field,
    SecretStr,
)

from .base import BOptions


class PostgreSQLOptions(BOptions):
    host: str = Field(min_length=1)
    database: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)
    port: int = Field(default=5432, ge=1, le=65535)
    pool_size: int = Field(default=10, ge=1)
    max_overflow: int = Field(default=5, ge=0)
    timeout: float = Field(default=5.0, gt=0)
    pool_recycle: int = Field(default=1800, ge=-1)
    pool_pre_ping: bool = True


class ClickHouseOptions(BOptions):
    host: str = Field(min_length=1)
    database: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)
    port: int = Field(default=8123, ge=1, le=65535)
    secure: bool = False
    timeout: int = Field(default=5, gt=0)
