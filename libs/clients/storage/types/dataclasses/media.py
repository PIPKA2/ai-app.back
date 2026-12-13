from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredMedia:
    key: str
    content_type: str
    size: int
    sha256: str
