from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationAsset:
    id: UUID
    user_id: UUID
    generation_id: UUID
    attempt_id: UUID
    output_index: int
    kind: str
    object_key: str = field(repr=False)
    content_type: str
    byte_size: int
    sha256: bytes
    created_at: datetime
