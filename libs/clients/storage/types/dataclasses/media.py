from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredMedia:
    key: str
    content_type: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class MediaPayload:
    content_type: str
    data: bytes = field(repr=False)
