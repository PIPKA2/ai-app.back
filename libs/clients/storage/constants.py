from types import MappingProxyType

from .keys import MediaFormat


MAX_MEDIA_BYTES = 64 * 1024 * 1024
MEDIA_CONTENT_TYPES = MappingProxyType({
    'image/png': MediaFormat.PNG,
    'video/mp4': MediaFormat.MP4,
})
