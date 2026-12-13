from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class DispatchRoute:
    id: UUID
    provider_id: UUID
    provider: str
    manifest_digest: str
    external_model_id: str
    manifest_version: int
    estimated_cost: Decimal
    cost_unit: str
    max_active_tasks: int


@dataclass(frozen=True, slots=True, kw_only=True)
class DispatchReservation:
    generation_id: UUID
    attempt_id: UUID
    account_id: UUID
