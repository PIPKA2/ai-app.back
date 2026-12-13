from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementCandidate:
    generation_id: UUID
    user_id: UUID
