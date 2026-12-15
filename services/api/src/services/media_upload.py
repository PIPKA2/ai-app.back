import asyncio
from collections.abc import AsyncIterable

from ai_storage.constants import MAX_MEDIA_BYTES, MEDIA_MAX_OUTPUTS
from ai_storage.errors import InvalidMedia, MediaStorageConflict, MediaStorageUnavailable
from ai_storage.types.dataclasses.media import MediaPayload
from ai_types.dtos.v1.attempts import SubmitIntentRequest
from anyio import CapacityLimiter, WouldBlock

from ..config.constants import MEDIA_OPERATION_CONTENT_TYPES, MEDIA_UPLOAD_READ_TIMEOUT
from ..errors.attempt_claims import (
    AttemptClaimUnavailable,
    InvalidMediaUpload,
    MediaClaimDenied,
    MediaUploadBusy,
    MediaUploadTooLarge,
)
from ..types.dataclasses.registry import ServiceIdentity
from .media_staging import MediaStagingService


class MediaUploadService:
    """Bounded, authenticated binary transport into trusted staging."""

    def __init__(self, *, staging: MediaStagingService, limiter: CapacityLimiter) -> None:
        self._staging = staging
        self._limiter = limiter

    @staticmethod
    def lengths(*, declared: str, content_length: str) -> tuple[int, ...]:
        if len(declared) > MEDIA_MAX_OUTPUTS * 10 or len(content_length) > 10:
            raise InvalidMediaUpload()
        parts = declared.split(",")
        if (
            not 1 <= len(parts) <= MEDIA_MAX_OUTPUTS
            or any(not p.isascii() or not p.isdecimal() or len(p) > 8 for p in parts)
            or not content_length.isascii()
            or not content_length.isdecimal()
        ):
            raise InvalidMediaUpload()
        lengths = tuple(map(int, parts))
        total = sum(lengths)
        if total > MAX_MEDIA_BYTES or int(content_length) > MAX_MEDIA_BYTES:
            raise MediaUploadTooLarge()
        if any(n < 1 for n in lengths) or total != int(content_length):
            raise InvalidMediaUpload()
        return lengths

    async def upload(
        self,
        *,
        identity: ServiceIdentity,
        request: SubmitIntentRequest,
        lengths: tuple[int, ...],
        content_type: str,
        stream: AsyncIterable[bytes],
    ) -> bool:
        if not 1 <= len(lengths) <= MEDIA_MAX_OUTPUTS or any(
            type(n) is not int or n <= 0 for n in lengths
        ):
            raise InvalidMediaUpload()
        total = sum(lengths)
        if total > MAX_MEDIA_BYTES:
            raise MediaUploadTooLarge()
        try:
            self._limiter.acquire_nowait()
        except WouldBlock:
            raise MediaUploadBusy() from None
        try:
            target = await self._staging.authorize(identity=identity, request=request)
            if (
                len(lengths) != target.result_count
                or MEDIA_OPERATION_CONTENT_TYPES.get(target.operation) != content_type
            ):
                raise InvalidMediaUpload()
            outputs: list[MediaPayload] = []
            buffer = bytearray()
            received = 0
            try:
                async with asyncio.timeout(MEDIA_UPLOAD_READ_TIMEOUT):
                    async for chunk in stream:
                        received += len(chunk)
                        if received > total:
                            raise InvalidMediaUpload()
                        view = memoryview(chunk)
                        while view:
                            needed = lengths[len(outputs)] - len(buffer)
                            buffer.extend(view[:needed])
                            view = view[needed:]
                            if len(buffer) == lengths[len(outputs)]:
                                outputs.append(
                                    MediaPayload(content_type=content_type, data=bytes(buffer))
                                )
                                buffer.clear()
            except TimeoutError:
                raise InvalidMediaUpload() from None
            if received != total or len(outputs) != len(lengths):
                raise InvalidMediaUpload()
            # Stage reauthorizes after the read and again after S3 I/O.
            try:
                return await self._staging.stage(
                    identity=identity, request=request, outputs=tuple(outputs)
                )
            except InvalidMedia:
                raise InvalidMediaUpload() from None
            except MediaStorageConflict:
                raise MediaClaimDenied() from None
            except MediaStorageUnavailable:
                raise AttemptClaimUnavailable() from None
        finally:
            self._limiter.release()
