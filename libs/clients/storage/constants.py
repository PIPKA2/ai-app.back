from types import MappingProxyType

from .keys import MediaFormat

MAX_MEDIA_BYTES = 64 * 1024 * 1024
MEDIA_CONTENT_TYPES = MappingProxyType(
    {
        "image/png": MediaFormat.PNG,
        "video/mp4": MediaFormat.MP4,
    }
)

MEDIA_MAX_PIXELS = 16_777_216
MEDIA_MAX_VIDEO_SECONDS = 120
MEDIA_DECODE_TIMEOUT = 20
MEDIA_MAX_OUTPUTS = 16
