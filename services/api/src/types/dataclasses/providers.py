from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderAccountSnapshot:
    id: UUID
    provider_id: UUID
    label: str
    status: str
    balance: Decimal | None
    reserved_balance: Decimal
    balance_unit: str | None
    max_concurrent_tasks: int
    active_tasks: int
