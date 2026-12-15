from typing import Self

from ai_config import BSettings
from ai_config.options import (
    ClickHouseOptions,
    PostgreSQLOptions,
    RedisOptions,
    S3Options,
)
from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    SecretStr,
    model_validator,
)

from .credential_keys import DevelopmentKeyOptions


class PostgreSQLCoreConfig(BSettings):
    postgres_host: str = Field(min_length=1)
    postgres_db: str = Field(min_length=1)
    postgres_core_user: str = Field(min_length=1)
    postgres_core_password: SecretStr = Field(min_length=1)

    @property
    def postgres(self) -> PostgreSQLOptions:
        return PostgreSQLOptions(
            host=self.postgres_host,
            database=self.postgres_db,
            username=self.postgres_core_user,
            password=self.postgres_core_password,
        )

    @classmethod
    def from_env(cls) -> Self:
        return cls()  # type: ignore[call-arg]  # BaseSettings loads required fields from env.


class MediaStagingOptions(S3Options):
    bucket: str = Field(min_length=3, max_length=63, pattern=r"^[a-z0-9][a-z0-9.-]*[a-z0-9]$")

    @model_validator(mode="after")
    def validate_origin(self) -> Self:
        url = self.endpoint_url
        if url.username or url.password or url.query or url.fragment or url.path not in (None, "/"):
            raise ValueError("Media staging requires a trusted S3 origin")
        return self


class AssetDownloadOptions(S3Options):
    bucket: str = Field(min_length=3, max_length=63, pattern=r"^[a-z0-9][a-z0-9.-]*[a-z0-9]$")

    @model_validator(mode="after")
    def validate_origin(self) -> Self:
        url = self.endpoint_url
        if (
            url.scheme != "https"
            or url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in (None, "/")
        ):
            raise ValueError("Asset download requires an HTTPS origin")
        return self


class QueueMonitorOptions(BaseModel):
    origin: HttpUrl
    username: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)
    vhost: str = Field(default="/", min_length=1, max_length=255)

    @model_validator(mode="after")
    def validate_origin(self) -> Self:
        url = self.origin
        if url.username or url.password or url.query or url.fragment or url.path not in (None, "/"):
            raise ValueError("Queue monitoring requires a trusted management origin")
        return self


class ResourceConfig(PostgreSQLCoreConfig):
    queue_monitor: QueueMonitorOptions | None = None
    analytics_read: ClickHouseOptions | None = None
    development_keys: DevelopmentKeyOptions | None = None
    asset_download: AssetDownloadOptions | None = None
    media_staging: MediaStagingOptions | None = None
    redis_auth_host: str = Field(min_length=1)
    redis_auth_password: SecretStr = Field(min_length=1)
    redis_runtime_host: str = Field(min_length=1)
    redis_runtime_password: SecretStr = Field(min_length=1)

    @property
    def redis_auth(self) -> RedisOptions:
        return RedisOptions(host=self.redis_auth_host, password=self.redis_auth_password)

    @property
    def redis_runtime(self) -> RedisOptions:
        return RedisOptions(host=self.redis_runtime_host, password=self.redis_runtime_password)

    @model_validator(mode="after")
    def validate_instances(self) -> Self:
        if self.analytics_read is not None and self.analytics_read.database != "analytics":
            raise ValueError("Analytics reader requires analytics database")
        if self.redis_auth_host == self.redis_runtime_host:
            raise ValueError("Redis Auth and Runtime require separate instances")
        if (
            self.asset_download
            and self.media_staging
            and self.asset_download.bucket != self.media_staging.bucket
        ):
            raise ValueError("Media staging and download require the same bucket")
        return self
