from dataclasses import dataclass
from datetime import datetime
from uuid import UUID
from ...types.enums.subscriptions import SubscriptionStatus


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
