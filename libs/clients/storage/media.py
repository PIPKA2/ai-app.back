from asyncio import to_thread
from base64 import b64encode
from hashlib import sha256
from typing import Any
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError

from .constants import MAX_MEDIA_BYTES, MEDIA_MAX_OUTPUTS
from .errors import InvalidMedia, MediaStorageConflict, MediaStorageUnavailable
from .keys import MediaFormat, output_key
from .types.dataclasses.media import MediaPayload, StoredMedia
from .validation import MediaValidator


class S3MediaStore:
    """Validate and stage obtained bytes; never fetch remote URLs.

    The caller must separately authorize the attempt and persist a fenced receipt.
    """

    def __init__(
        self, *, client: Any, bucket: str, validator: MediaValidator | None = None
    ) -> None:
        if not bucket or len(bucket) > 63:
            raise ValueError("Invalid bucket")
        self._client = client
        self._bucket = bucket
        self._validator = validator or MediaValidator()

    async def stage(
        self,
        *,
        user_id: UUID,
        generation_id: UUID,
        attempt_id: UUID,
        output_index: int,
        data: bytes,
        content_type: str,
    ) -> StoredMedia:
        if type(output_index) is not int or not 0 <= output_index < MEDIA_MAX_OUTPUTS:
            raise InvalidMedia()
        media_format = await to_thread(
            self._validator.validate, data=data, content_type=content_type
        )
        return await self._put(
            user_id=user_id,
            generation_id=generation_id,
            attempt_id=attempt_id,
            output_index=output_index,
            data=data,
            content_type=content_type,
            media_format=media_format,
        )

    async def stage_batch(
        self,
        *,
        user_id: UUID,
        generation_id: UUID,
        attempt_id: UUID,
        outputs: tuple[MediaPayload, ...],
        expected_count: int,
        expected_content_type: str,
    ) -> tuple[StoredMedia, ...]:
        if (
            type(expected_count) is not int
            or not 1 <= expected_count <= MEDIA_MAX_OUTPUTS
            or len(outputs) != expected_count
            or sum(len(item.data) for item in outputs) > MAX_MEDIA_BYTES
            or any(item.content_type != expected_content_type for item in outputs)
        ):
            raise InvalidMedia()
        # Validate the entire batch before the first external side effect.
        formats = [
            await to_thread(
                self._validator.validate, data=item.data, content_type=item.content_type
            )
            for item in outputs
        ]
        return tuple(
            [
                await self._put(
                    user_id=user_id,
                    generation_id=generation_id,
                    attempt_id=attempt_id,
                    output_index=index,
                    data=item.data,
                    content_type=item.content_type,
                    media_format=media_format,
                )
                for index, (item, media_format) in enumerate(zip(outputs, formats, strict=True))
            ]
        )

    async def _put(
        self,
        *,
        user_id: UUID,
        generation_id: UUID,
        attempt_id: UUID,
        output_index: int,
        data: bytes,
        content_type: str,
        media_format: MediaFormat,
    ) -> StoredMedia:
        key = output_key(
            user_id=user_id,
            generation_id=generation_id,
            attempt_id=attempt_id,
            output_index=output_index,
            media_format=media_format,
        )
        digest = sha256(data)
        checksum = b64encode(digest.digest()).decode("ascii")
        try:
            try:
                await to_thread(
                    self._client.put_object,
                    Bucket=self._bucket,
                    Key=key,
                    Body=data,
                    ContentType=content_type,
                    ContentLength=len(data),
                    ChecksumSHA256=checksum,
                    IfNoneMatch="*",
                )
            except ClientError as error:
                # A replay may reuse exactly the same bytes, never overwrite.
                if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 412:
                    raise MediaStorageUnavailable() from None
            head = await to_thread(
                self._client.head_object, Bucket=self._bucket, Key=key, ChecksumMode="ENABLED"
            )
        except (BotoCoreError, ClientError):
            raise MediaStorageUnavailable() from None
        if (
            head.get("ContentLength") != len(data)
            or head.get("ContentType") != content_type
            or head.get("ChecksumSHA256") != checksum
        ):
            raise MediaStorageConflict()
        return StoredMedia(
            key=key, content_type=content_type, size=len(data), sha256=digest.hexdigest()
        )
