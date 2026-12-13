from asyncio import to_thread
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class S3Options:
    endpoint_url: str
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    region: str = "us-east-1"


class S3Connection:
    def __init__(self, *, options: S3Options) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator[Any]:
        import boto3
        from botocore.config import Config

        options = self._options
        client = await to_thread(
            boto3.client, "s3", endpoint_url=options.endpoint_url,
            aws_access_key_id=options.access_key,
            aws_secret_access_key=options.secret_key, region_name=options.region,
            config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=30,
                          max_pool_connections=10, s3={"addressing_style": "path"}),
        )
        try:
            yield client
        finally:
            await to_thread(client.close)
