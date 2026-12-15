"""Explicit local bucket provisioning; never expose anonymous media."""

import asyncio
from os import environ
from typing import Any

from ai_config.options import S3Options
from ai_storage.connection import S3Connection
from botocore.exceptions import ClientError
from pydantic import HttpUrl, SecretStr


def ensure_private_bucket(*, client: Any, bucket: str) -> None:
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        if code not in ("404", "NoSuchBucket", "NotFound"):
            raise
        client.create_bucket(Bucket=bucket)
    # Local MinIO provisioning: refuse an unexpected policy rather than changing it.
    try:
        client.get_bucket_policy(Bucket=bucket)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "NoSuchBucketPolicy":
            raise
    else:
        raise RuntimeError("Unexpected bucket policy; review it before provisioning")
    # Set private ACL on S3 deployments that support ACLs. MinIO does not.
    # Production requires bucket-owner-enforced / public-access-block policy
    # configured via deployment IAM, not application credentials.


async def run() -> None:
    async with S3Connection(
        options=S3Options(
            endpoint_url=HttpUrl(environ["S3_ENDPOINT"]),
            access_key=SecretStr(environ["S3_ACCESS_KEY"]),
            secret_key=SecretStr(environ["S3_SECRET_KEY"]),
        )
    ).open() as client:
        await asyncio.to_thread(
            ensure_private_bucket,
            client=client,
            bucket=environ.get("S3_MEDIA_BUCKET", "user-generations"),
        )


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
