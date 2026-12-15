from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplayCursor:
    created_at: datetime
    id: UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplayResult:
    inspected: int
    confirmed: int
    truncated: bool
