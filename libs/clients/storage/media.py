from asyncio import to_thread
from base64 import b64encode
from hashlib import sha256
from typing import Any
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError

from .constants import MAX_MEDIA_BYTES, MEDIA_CONTENT_TYPES
from .errors import InvalidMedia, MediaStorageConflict, MediaStorageUnavailable
from .keys import MediaFormat, output_key
from .types.dataclasses.media import StoredMedia


class S3MediaStore:
    """Bounded staging of already obtained bytes; never fetches remote URLs.

    Object integrity is necessary, not sufficient, for accepting a generation.
    The caller must separately verify the media and persist a fenced receipt.
    """

    def __init__(self, *, client: Any, bucket: str) -> None:
        if not bucket or len(bucket) > 63:
            raise ValueError('Invalid bucket')
        self._client = client
        self._bucket = bucket

    @staticmethod
    def _check_media(*, data: bytes, content_type: str) -> MediaFormat:
        media_format = MEDIA_CONTENT_TYPES.get(content_type)
        if type(data) is not bytes or not 1 <= len(data) <= MAX_MEDIA_BYTES:
            raise InvalidMedia()
        # Shallow container signatures only; full decoding is a separate step.
        if media_format is MediaFormat.PNG and data.startswith(b'\x89PNG\r\n\x1a\n'):
            return media_format
        if (media_format is MediaFormat.MP4 and len(data) >= 16
                and data[4:8] == b'ftyp' and 16 <= int.from_bytes(data[:4], 'big') <= len(data)):
            return media_format
        raise InvalidMedia()

    async def stage(self, *, user_id: UUID, generation_id: UUID, attempt_id: UUID,
                    output_index: int, data: bytes, content_type: str) -> StoredMedia:
        media_format = self._check_media(data=data, content_type=content_type)
        if not 0 <= output_index < 16:
            raise InvalidMedia()
        key = output_key(user_id=user_id, generation_id=generation_id, attempt_id=attempt_id,
                         output_index=output_index, media_format=media_format)
        digest = sha256(data)
        checksum = b64encode(digest.digest()).decode('ascii')
        try:
            try:
                await to_thread(self._client.put_object, Bucket=self._bucket, Key=key,
                    Body=data, ContentType=content_type, ContentLength=len(data),
                    ChecksumSHA256=checksum, IfNoneMatch='*')
            except ClientError as error:
                # A replay may reuse exactly the same bytes, never overwrite.
                if error.response.get('ResponseMetadata', {}).get('HTTPStatusCode') != 412:
                    raise MediaStorageUnavailable() from None
            head = await to_thread(self._client.head_object, Bucket=self._bucket, Key=key,
                                   ChecksumMode='ENABLED')
        except (BotoCoreError, ClientError):
            raise MediaStorageUnavailable() from None
        if (head.get('ContentLength') != len(data) or head.get('ContentType') != content_type
                or head.get('ChecksumSHA256') != checksum):
            raise MediaStorageConflict()
        return StoredMedia(key=key, content_type=content_type, size=len(data), sha256=digest.hexdigest())
