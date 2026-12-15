from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from ai_api.errors.identity import PermissionDenied
from ai_api.errors.subscriptions import InvalidSubscriptionOperation, SubscriptionConflict
from ai_api.services.subscriptions import SubscriptionService
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.subscriptions import Subscription, SubscriptionPlan
from ai_api.types.dataclasses.uow import UnitOfWork
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.enums.subscriptions import SubscriptionStatus


@pytest.fixture
def setup_service():
    admin = UserAccount(id=uuid4(), email="admin@example.test", role="admin", status="active")
    target = UserAccount(id=uuid4(), email="user@example.test", role="user", status="active")
    actor = AuthenticatedUser(
        user=admin,
        session=SessionIdentity(
            user_id=admin.id,
            session_id=uuid4(),
            auth_version=0,
        ),
    )
    plan = SubscriptionPlan(id=uuid4(), slug="fixture", version=1, entitlements={})
    repo, users = AsyncMock(), AsyncMock()
    users.get.side_effect = lambda user_id, **_: {admin.id: admin, target.id: target}.get(user_id)
    repo.event.return_value = None
    repo.current.return_value = None
    repo.enabled_plan.return_value = plan
    tx = UnitOfWork(
        api_keys=AsyncMock(),
        users=users,
        wallets=AsyncMock(),
        subscriptions=repo,
        provider_accounts=AsyncMock(),
        ledger=AsyncMock(),
        holds=AsyncMock(),
        generation_charges=AsyncMock(),
        generations=AsyncMock(),
    )

    class Uow:
        @asynccontextmanager
        async def open(self) -> AsyncIterator[UnitOfWork]:
            yield tx

    return SubscriptionService(uow=Uow()), repo, users, actor, target, plan


@pytest.mark.asyncio
async def test_grant_and_replay(setup_service):
    service, repo, _, actor, user, plan = setup_service
    args = dict(
        actor=actor,
        user_id=user.id,
        plan_id=plan.id,
        period_end=datetime.now(UTC) + timedelta(days=30),
        reason="fixture",
        key="key-1",
    )
    sub = await service.grant(**args)
    assert sub.is_entitled(at=datetime.now(UTC)) and sub.cancel_at_period_end
    event = repo.append.call_args.args[0]
    assert event.actor_id == actor.user.id and event.event_type == "manual_grant"
    assert event.subscription_id == sub.id and event.version == 0
    repo.event.return_value = event
    repo.get.return_value = sub
    assert await service.grant(**args) == sub
    repo.create.assert_awaited_once_with(sub)
    repo.append.assert_awaited_once()
    with pytest.raises(SubscriptionConflict):
        await service.grant(**{**args, "reason": "different"})


@pytest.mark.asyncio
async def test_expire_stale_manual_and_grant(setup_service):
    service, repo, _, actor, user, plan = setup_service
    now = datetime.now(UTC)
    stale = Subscription(
        id=uuid4(),
        user_id=user.id,
        plan_id=plan.id,
        status=SubscriptionStatus.ACTIVE,
        period_start=now - timedelta(days=60),
        period_end=now - timedelta(days=1),
        cancel_at_period_end=True,
        version=0,
    )
    repo.current.return_value = stale
    new = await service.grant(
        actor=actor,
        user_id=user.id,
        plan_id=plan.id,
        period_end=now + timedelta(days=30),
        reason="fixture",
        key="new",
    )
    assert new.id != stale.id
    expired = repo.update.call_args.args[0]
    assert expired.status == SubscriptionStatus.EXPIRED and expired.version == 1
    assert [call.args[0].event_type for call in repo.append.await_args_list] == [
        "expired",
        "manual_grant",
    ]


@pytest.mark.asyncio
async def test_paid_subscription_and_expired_grant_are_rejected(setup_service):
    service, repo, _, actor, user, plan = setup_service
    now = datetime.now(UTC)
    args = dict(actor=actor, user_id=user.id, plan_id=plan.id, reason="fixture", key="key-1")
    with pytest.raises(InvalidSubscriptionOperation):
        await service.grant(**args, period_end=now - timedelta(days=1))
    paid = Subscription(
        id=uuid4(),
        user_id=user.id,
        plan_id=plan.id,
        status=SubscriptionStatus.ACTIVE,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=10),
        cancel_at_period_end=False,
        version=0,
        payment_provider="fixture-psp",
    )
    repo.current.return_value = paid
    repo.get.return_value = paid
    with pytest.raises(SubscriptionConflict):
        await service.grant(**args, period_end=now + timedelta(days=30))
    with pytest.raises(SubscriptionConflict):
        await service.revoke(
            actor=actor, user_id=user.id, subscription_id=paid.id, reason="fixture", key="revoke"
        )
    repo.create.assert_not_awaited()
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_revoke_is_versioned_and_idempotent(setup_service):
    service, repo, _, actor, user, plan = setup_service
    now = datetime.now(UTC)
    sub = Subscription(
        id=uuid4(),
        user_id=user.id,
        plan_id=plan.id,
        status=SubscriptionStatus.ACTIVE,
        period_start=now - timedelta(days=1),
        period_end=now + timedelta(days=30),
        cancel_at_period_end=True,
        version=0,
    )
    repo.get.return_value = sub
    args = dict(
        actor=actor, user_id=user.id, subscription_id=sub.id, reason="fixture", key="revoke"
    )
    revoked = await service.revoke(**args)
    assert revoked.status == SubscriptionStatus.CANCELLED and revoked.version == 1
    assert not revoked.is_entitled(at=now)
    repo.get.return_value = revoked
    repo.event.return_value = repo.append.call_args.args[0]
    assert await service.revoke(**args) == revoked
    repo.update.assert_awaited_once()
    repo.append.assert_awaited_once()


@pytest.mark.asyncio
async def test_admin_rechecked_and_plans_paginated(setup_service):
    service, repo, _, actor, user, plan = setup_service
    from dataclasses import replace

    repo.plans.return_value = (plan, replace(plan, id=uuid4()))
    page = await service.plans(after=None, limit=1)
    assert page.items == (plan,) and page.next_cursor == plan.id
    repo.plans.assert_awaited_once_with(after=None, limit=2)
    with pytest.raises(PermissionDenied):
        await service.grant(
            actor=replace(actor, user=user),
            user_id=user.id,
            plan_id=plan.id,
            period_end=datetime.now(UTC) + timedelta(days=30),
            reason="fixture",
            key="key",
        )
    repo.create.assert_not_awaited()
