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
    payment_provider: str | None = None

    def is_entitled(self, *, at: datetime) -> bool:
        if at.utcoffset() is None:
            raise ValueError("Timezone-aware timestamp required")
        return (
            self.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING)
            and self.period_start <= at < self.period_end
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SubscriptionPlan:
    id: UUID
    slug: str
    version: int
    entitlements: dict[str, object]


@dataclass(frozen=True, slots=True, kw_only=True)
class SubscriptionEvent:
    id: UUID
    subscription_id: UUID
    operation_key: str
    status: SubscriptionStatus
    version: int
    event_type: str
    actor_id: UUID | None
    reason: str | None
    occurred_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class SubscriptionPlanPage:
    items: tuple[SubscriptionPlan, ...]
    next_cursor: UUID | None
