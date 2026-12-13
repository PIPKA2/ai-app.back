from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class SubscriptionStatus(StrEnum):
    PENDING = "pending"
    TRIALING = "trialing"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True, kw_only=True)
class Subscription:
    id: UUID
    user_id: UUID
    plan_id: UUID
    status: SubscriptionStatus
    period_start: datetime
    period_end: datetime
    cancel_at_period_end: bool
    version: int

    def is_entitled(self, *, at: datetime) -> bool:
        if at.utcoffset() is None:
            raise ValueError("Timezone-aware timestamp required")
        return (
            self.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING)
            and self.period_start <= at < self.period_end
        )
