from uuid import UUID

from ai_config import BSettings
from pydantic import Field, HttpUrl, SecretStr, field_validator


class MockWorkerConfig(BSettings):
    control_url: HttpUrl
    mock_upstream_url: HttpUrl
    worker_service_id: UUID
    worker_bootstrap_secret: SecretStr = Field(min_length=1)
    worker_broker_url: SecretStr = Field(min_length=1)
    worker_interval: float = Field(default=1, gt=0, le=3600, allow_inf_nan=False)
    worker_error_interval: float = Field(default=5, gt=0, le=3600, allow_inf_nan=False)

    @field_validator("control_url", "mock_upstream_url")
    @classmethod
    def origin_only(cls, value: HttpUrl) -> HttpUrl:
        if (
            value.username
            or value.password
            or value.query
            or value.fragment
            or value.path not in (None, "/")
        ):
            raise ValueError("Expected an HTTP origin")
        return value
