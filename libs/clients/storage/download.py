from asyncio import to_thread
from typing import Any
from urllib.parse import urlsplit

from botocore.exceptions import BotoCoreError, ClientError

from .errors import MediaStorageUnavailable


class S3DownloadSigner:
    """Sign GET only, with explicit bucket and dedicated read-only credentials."""

    def __init__(self, *, client: Any, bucket: str) -> None:
        if not bucket or len(bucket) > 63:
            raise ValueError("Invalid bucket")
        self._client = client
        self._bucket = bucket

    async def sign(self, *, key: str, filename: str, content_type: str, expires_in: int) -> str:
        try:
            url = await to_thread(
                self._client.generate_presigned_url,
                "get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": key,
                    "ResponseContentType": content_type,
                    "ResponseContentDisposition": f'attachment; filename="{filename}"',
                },
                ExpiresIn=expires_in,
                HttpMethod="GET",
            )
        except (BotoCoreError, ClientError, ValueError):
            raise MediaStorageUnavailable() from None
        if not isinstance(url, str):
            raise MediaStorageUnavailable()
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise MediaStorageUnavailable()
        return url
