import json
import math
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from .constants import (
    MAX_MEDIA_BYTES,
    MEDIA_CONTENT_TYPES,
    MEDIA_DECODE_TIMEOUT,
    MEDIA_MAX_PIXELS,
    MEDIA_MAX_VIDEO_SECONDS,
)
from .errors import InvalidMedia, MediaStorageUnavailable
from .keys import MediaFormat


class MediaValidator:
    """Decode bounded local data, never open provider-controlled URLs.

    FFmpeg must run in a resource-limited, network-denied media process in
    production. A subprocess timeout is not an OS sandbox.
    """

    def __init__(self, *, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> None:
        self._ffmpeg = ffmpeg
        self._ffprobe = ffprobe

    @staticmethod
    def _png(data: bytes) -> None:
        if not data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82"):
            raise InvalidMedia()
        try:
            with Image.open(BytesIO(data), formats=["PNG"]) as image:
                if (
                    image.width * image.height > MEDIA_MAX_PIXELS
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise InvalidMedia()
                image.verify()
            with Image.open(BytesIO(data), formats=["PNG"]) as image:
                image.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise InvalidMedia() from None

    def _video(self, data: bytes) -> None:
        if (
            len(data) < 16
            or data[4:8] != b"ftyp"
            or not 16 <= int.from_bytes(data[:4], "big") <= len(data)
        ):
            raise InvalidMedia()
        try:
            with TemporaryDirectory(prefix="ai-media-") as directory:
                path = Path(directory) / "input.mp4"
                path.write_bytes(data)
                source = [
                    "-f",
                    "mov",
                    "-protocol_whitelist",
                    "file",
                    "-enable_drefs",
                    "0",
                    "-use_absolute_path",
                    "0",
                    "-max_alloc",
                    str(MAX_MEDIA_BYTES),
                ]
                probe = subprocess.run(
                    [
                        self._ffprobe,
                        "-v",
                        "error",
                        *source,
                        "-select_streams",
                        "v:0",
                        "-show_entries",
                        "stream=width,height:format=duration",
                        "-of",
                        "json",
                        str(path),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=MEDIA_DECODE_TIMEOUT,
                    check=True,
                )
                metadata = json.loads(probe.stdout)
                (stream,) = metadata["streams"]
                width, height = stream["width"], stream["height"]
                duration = float(metadata["format"]["duration"])
                if (
                    not (
                        type(width) is int
                        and type(height) is int
                        and width > 0
                        and height > 0
                        and width * height <= MEDIA_MAX_PIXELS
                    )
                    or not math.isfinite(duration)
                    or not 0 < duration <= MEDIA_MAX_VIDEO_SECONDS
                ):
                    raise InvalidMedia()
                decoded = subprocess.run(
                    [
                        self._ffmpeg,
                        "-nostdin",
                        "-v",
                        "error",
                        "-xerror",
                        *source,
                        "-threads",
                        "1",
                        "-max_pixels",
                        str(MEDIA_MAX_PIXELS),
                        "-i",
                        str(path),
                        "-map",
                        "0:v:0",
                        "-an",
                        "-sn",
                        "-dn",
                        "-threads",
                        "1",
                        "-f",
                        "null",
                        "-progress",
                        "pipe:1",
                        "-nostats",
                        "-",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=MEDIA_DECODE_TIMEOUT,
                    check=True,
                )
                frames = [
                    int(line.split(b"=", 1)[1])
                    for line in decoded.stdout.splitlines()
                    if line.startswith(b"frame=")
                ]
                if not frames or frames[-1] <= 0 or b"progress=end" not in decoded.stdout:
                    raise InvalidMedia()
        except FileNotFoundError:
            raise MediaStorageUnavailable() from None
        except (
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
            ValueError,
            KeyError,
            TypeError,
        ):
            raise InvalidMedia() from None
        except OSError:
            raise MediaStorageUnavailable() from None

    def validate(self, *, data: bytes, content_type: str) -> MediaFormat:
        media_format = MEDIA_CONTENT_TYPES.get(content_type)
        if type(data) is not bytes or not 1 <= len(data) <= MAX_MEDIA_BYTES:
            raise InvalidMedia()
        if media_format is MediaFormat.PNG:
            self._png(data)
        elif media_format is MediaFormat.MP4:
            self._video(data)
        else:
            raise InvalidMedia()
        return media_format
