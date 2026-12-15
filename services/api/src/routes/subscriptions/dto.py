from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from ai_types.interfaces import BModel
from pydantic import AwareDatetime, StringConstraints

from ...config.constants import MAX_ADJUSTMENT_REASON_LENGTH
from ...types.dataclasses.subscriptions import Subscription, SubscriptionPlanPage
from ...types.enums.subscriptions import SubscriptionStatus


class PlanResponse(BModel):
    id: UUID
    slug: str
    version: int
    entitlements: dict[str, object]


class PlanPageResponse(BModel):
    items: list[PlanResponse]
    next_cursor: UUID | None

    @classmethod
    def from_page(cls, page: SubscriptionPlanPage) -> "PlanPageResponse":
        return cls(
            items=[
                PlanResponse(id=p.id, slug=p.slug, version=p.version, entitlements=p.entitlements)
                for p in page.items
            ],
            next_cursor=page.next_cursor,
        )


class SubscriptionResponse(BModel):
    id: UUID
    plan_id: UUID
    status: SubscriptionStatus
    period_start: datetime
    period_end: datetime
    cancel_at_period_end: bool
    entitled: bool
    version: int

    @classmethod
    def from_subscription(cls, sub: Subscription) -> "SubscriptionResponse":
        return cls(
            id=sub.id,
            plan_id=sub.plan_id,
            status=sub.status,
            period_start=sub.period_start,
            period_end=sub.period_end,
            cancel_at_period_end=sub.cancel_at_period_end,
            entitled=sub.is_entitled(at=datetime.now(UTC)),
            version=sub.version,
        )


class SubscriptionGrantRequest(BModel):
    plan_id: UUID
    period_end: AwareDatetime
    reason: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_ADJUSTMENT_REASON_LENGTH
        ),
    ]


class SubscriptionRevokeRequest(BModel):
    reason: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_ADJUSTMENT_REASON_LENGTH
        ),
    ]
