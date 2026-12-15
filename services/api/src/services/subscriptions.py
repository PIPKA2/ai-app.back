from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..config.constants import (
    MAX_ADJUSTMENT_REASON_LENGTH,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    MAX_MANUAL_SUBSCRIPTION_DAYS,
    MAX_SUBSCRIPTION_PAGE_SIZE,
)
from ..errors.identity import PermissionDenied, ResourceNotFound
from ..errors.subscriptions import (
    InvalidSubscriptionOperation,
    SubscriptionConflict,
    SubscriptionUnavailable,
)
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.subscriptions import Subscription, SubscriptionEvent, SubscriptionPlanPage
from ..types.dataclasses.uow import UnitOfWork
from ..types.enums.subscriptions import SubscriptionStatus
from ..types.protocols.uow import UnitOfWorkProtocol


class SubscriptionService:
    """Manual grants only; payment-provider subscriptions are never mutated here."""

    def __init__(self, *, uow: UnitOfWorkProtocol) -> None:
        self._uow = uow

    async def plans(self, *, after: UUID | None, limit: int) -> SubscriptionPlanPage:
        if not 1 <= limit <= MAX_SUBSCRIPTION_PAGE_SIZE:
            raise InvalidSubscriptionOperation()
        try:
            async with self._uow.open() as transaction:
                items = await transaction.subscriptions.plans(after=after, limit=limit + 1)
        except SQLAlchemyError as exc:
            raise SubscriptionUnavailable() from exc
        return SubscriptionPlanPage(
            items=items[:limit], next_cursor=items[limit - 1].id if len(items) > limit else None
        )

    async def current(self, *, user_id: UUID) -> Subscription | None:
        try:
            async with self._uow.open() as transaction:
                return await transaction.subscriptions.current(user_id)
        except SQLAlchemyError as exc:
            raise SubscriptionUnavailable() from exc

    @staticmethod
    async def _authorize(
        transaction: UnitOfWork, *, actor: AuthenticatedUser, user_id: UUID
    ) -> None:
        # Acquire user rows in stable order, including self-grants, to avoid lock inversion.
        users = {}
        for identity in sorted({actor.user.id, user_id}):
            users[identity] = await transaction.users.get(identity, for_update=True)
        admin = users[actor.user.id]
        if (
            admin is None
            or admin.role != "admin"
            or admin.status != "active"
            or admin.auth_version != actor.session.auth_version
        ):
            raise PermissionDenied()
        target = users[user_id]
        if target is None:
            raise ResourceNotFound()
        if target.status != "active":
            raise SubscriptionConflict()

    @staticmethod
    def _validate_key_reason(*, key: str, reason: str) -> str:
        reason = reason.strip()
        if (
            not 1 <= len(key) <= MAX_IDEMPOTENCY_KEY_LENGTH
            or any(not 33 <= ord(c) <= 126 for c in key)
            or not 1 <= len(reason) <= MAX_ADJUSTMENT_REASON_LENGTH
        ):
            raise InvalidSubscriptionOperation()
        return reason

    @staticmethod
    async def _record(
        transaction: UnitOfWork,
        *,
        subscription: Subscription,
        key: str,
        event_type: str,
        at: datetime,
        actor_id: UUID | None = None,
        reason: str | None = None,
    ) -> None:
        await transaction.subscriptions.append(
            SubscriptionEvent(
                id=uuid4(),
                subscription_id=subscription.id,
                operation_key=key,
                status=subscription.status,
                version=subscription.version,
                event_type=event_type,
                actor_id=actor_id,
                reason=reason,
                occurred_at=at,
            )
        )

    async def grant(
        self,
        *,
        actor: AuthenticatedUser,
        user_id: UUID,
        plan_id: UUID,
        period_end: datetime,
        reason: str,
        key: str,
    ) -> Subscription:
        reason = self._validate_key_reason(key=key, reason=reason)
        if period_end.utcoffset() is None:
            raise InvalidSubscriptionOperation()
        operation = f"manual-grant:{actor.user.id}:{key}"
        try:
            async with self._uow.open() as transaction:
                await self._authorize(transaction, actor=actor, user_id=user_id)
                repo = transaction.subscriptions
                previous = await repo.event(operation)
                if previous is not None:
                    existing = await repo.get(previous.subscription_id)
                    if (
                        existing is None
                        or existing.user_id != user_id
                        or existing.plan_id != plan_id
                        or existing.period_end != period_end
                        or previous.reason != reason
                        or previous.event_type != "manual_grant"
                        or previous.actor_id != actor.user.id
                    ):
                        raise SubscriptionConflict()
                    return existing
                now = datetime.now(UTC)
                if not now < period_end <= now + timedelta(days=MAX_MANUAL_SUBSCRIPTION_DAYS):
                    raise InvalidSubscriptionOperation()
                if await repo.enabled_plan(plan_id) is None:
                    raise ResourceNotFound()
                current = await repo.current(user_id, for_update=True)
                if current is not None:
                    if current.payment_provider is not None or current.period_end > now:
                        raise SubscriptionConflict()
                    expired = replace(
                        current, status=SubscriptionStatus.EXPIRED, version=current.version + 1
                    )
                    await repo.update(expired, at=now)
                    await self._record(
                        transaction,
                        subscription=expired,
                        key=f"expire:{expired.id}",
                        event_type="expired",
                        at=now,
                    )
                subscription = Subscription(
                    id=uuid4(),
                    user_id=user_id,
                    plan_id=plan_id,
                    status=SubscriptionStatus.ACTIVE,
                    period_start=now,
                    period_end=period_end,
                    cancel_at_period_end=True,
                    version=0,
                )
                await repo.create(subscription)
                await self._record(
                    transaction,
                    subscription=subscription,
                    key=operation,
                    event_type="manual_grant",
                    at=now,
                    actor_id=actor.user.id,
                    reason=reason,
                )
                return subscription
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise SubscriptionConflict() from exc
            raise SubscriptionUnavailable() from exc
        except SQLAlchemyError as exc:
            raise SubscriptionUnavailable() from exc

    async def revoke(
        self,
        *,
        actor: AuthenticatedUser,
        user_id: UUID,
        subscription_id: UUID,
        reason: str,
        key: str,
    ) -> Subscription:
        reason = self._validate_key_reason(key=key, reason=reason)
        operation = f"manual-revoke:{actor.user.id}:{key}"
        try:
            async with self._uow.open() as transaction:
                await self._authorize(transaction, actor=actor, user_id=user_id)
                repo = transaction.subscriptions
                current = await repo.get(subscription_id, for_update=True)
                if current is None or current.user_id != user_id:
                    raise ResourceNotFound()
                previous = await repo.event(operation)
                if previous is not None:
                    if (
                        previous.subscription_id != subscription_id
                        or previous.reason != reason
                        or previous.event_type != "manual_revoke"
                        or previous.actor_id != actor.user.id
                    ):
                        raise SubscriptionConflict()
                    return current
                now = datetime.now(UTC)
                if current.payment_provider is not None or not current.is_entitled(at=now):
                    raise SubscriptionConflict()
                revoked = replace(
                    current, status=SubscriptionStatus.CANCELLED, version=current.version + 1
                )
                await repo.update(revoked, at=now)
                await self._record(
                    transaction,
                    subscription=revoked,
                    key=operation,
                    event_type="manual_revoke",
                    at=now,
                    actor_id=actor.user.id,
                    reason=reason,
                )
                return revoked
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise SubscriptionConflict() from exc
            raise SubscriptionUnavailable() from exc
        except SQLAlchemyError as exc:
            raise SubscriptionUnavailable() from exc
