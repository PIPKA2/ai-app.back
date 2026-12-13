from dataclasses import dataclass
from uuid import UUID

from ..enums.generation import GenerationStatus


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementCandidate:
    generation_id: UUID
    user_id: UUID
    status: GenerationStatus = GenerationStatus.UPLOADING
