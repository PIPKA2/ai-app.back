from pydantic import (
    Field,
    HttpUrl,
    SecretStr,
)

from .base import BOptions


class S3Options(BOptions):
    endpoint_url: HttpUrl
    access_key: SecretStr = Field(min_length=1)
    secret_key: SecretStr = Field(min_length=1)
    region: str = "us-east-1"
