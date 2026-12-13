from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class MediaTarget:
    user_id: UUID
    operation: str
    result_count: int
