from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ....errors.subscriptions import SubscriptionConflict
from ....types.dataclasses.subscriptions import Subscription, SubscriptionEvent, SubscriptionPlan
from ....types.enums.subscriptions import SubscriptionStatus
from .. import queries
from ..models.subscriptions import (
    SubscriptionEventModel,
    SubscriptionPlanModel,
    UserSubscriptionModel,
)


class SubscriptionRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _subscription(row: UserSubscriptionModel) -> Subscription:
        return Subscription(
            id=row.id,
            user_id=row.user_id,
            plan_id=row.plan_id,
            status=SubscriptionStatus(row.status),
            period_start=row.period_start,
            period_end=row.period_end,
            cancel_at_period_end=row.cancel_at_period_end,
            version=row.version,
            payment_provider=row.payment_provider,
        )

    @staticmethod
    def _plan(row: SubscriptionPlanModel) -> SubscriptionPlan:
        return SubscriptionPlan(
            id=row.id, slug=row.slug, version=row.version, entitlements=dict(row.entitlements)
        )

    async def current(self, user_id: UUID, *, for_update: bool = False) -> Subscription | None:
        stmt = queries.current_subscription(user_id, for_update=for_update)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._subscription(row) if row is not None else None

    async def get(self, subscription_id: UUID, *, for_update: bool = False) -> Subscription | None:
        stmt = queries.subscription_by_id(subscription_id, for_update=for_update)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._subscription(row) if row is not None else None

    async def plans(self, *, after: UUID | None, limit: int) -> tuple[SubscriptionPlan, ...]:
        stmt = queries.subscription_plans(after=after, limit=limit)
        rows = (await self._session.scalars(stmt)).all()
        return tuple(self._plan(row) for row in rows)

    async def enabled_plan(self, plan_id: UUID) -> SubscriptionPlan | None:
        stmt = queries.enabled_subscription_plan(plan_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._plan(row) if row is not None else None

    async def create(self, subscription: Subscription) -> None:
        self._session.add(
            UserSubscriptionModel(
                id=subscription.id,
                user_id=subscription.user_id,
                plan_id=subscription.plan_id,
                status=subscription.status,
                period_start=subscription.period_start,
                period_end=subscription.period_end,
                cancel_at_period_end=subscription.cancel_at_period_end,
                version=subscription.version,
                payment_provider=subscription.payment_provider,
            )
        )
        await self._session.flush()

    async def update(self, subscription: Subscription, *, at: datetime) -> None:
        stmt = queries.update_subscription(subscription, at=at)
        result = await self._session.execute(stmt)
        if result.scalar_one_or_none() is None:
            raise SubscriptionConflict()

    async def event(self, operation_key: str) -> SubscriptionEvent | None:
        stmt = queries.subscription_event(operation_key)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return SubscriptionEvent(
            id=row.id,
            subscription_id=row.subscription_id,
            operation_key=row.operation_key,
            status=SubscriptionStatus(row.status),
            version=row.version,
            event_type=row.event_type,
            actor_id=row.actor_id,
            reason=row.reason,
            occurred_at=row.occurred_at,
        )

    async def append(self, event: SubscriptionEvent) -> None:
        self._session.add(
            SubscriptionEventModel(
                id=event.id,
                subscription_id=event.subscription_id,
                operation_key=event.operation_key,
                status=event.status,
                version=event.version,
                event_type=event.event_type,
                actor_id=event.actor_id,
                reason=event.reason,
                occurred_at=event.occurred_at,
            )
        )
        await self._session.flush()
