from enum import StrEnum
from uuid import UUID


class MediaFormat(StrEnum):
    PNG = "png"
    JPEG = "jpg"
    WEBP = "webp"
    MP4 = "mp4"
    WEBM = "webm"


def output_key(
    *,
    user_id: UUID,
    generation_id: UUID,
    attempt_id: UUID,
    output_index: int,
    media_format: MediaFormat,
) -> str:
    if not 0 <= output_index <= 2147483647:
        raise ValueError("Invalid output index")
    if not isinstance(media_format, MediaFormat):
        raise TypeError("MediaFormat required")
    return (
        f"users/{user_id}/generations/{generation_id}/"
        f"attempts/{attempt_id}/{output_index}.{media_format.value}"
    )
