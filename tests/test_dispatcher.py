from contextlib import asynccontextmanager
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.dispatcher import DispatchRepository
from ai_api.errors.dispatcher import DispatchUnavailable
from ai_api.errors.registry import RegistryUnavailable
from ai_api.services.dispatcher import Dispatcher
from ai_api.types.dataclasses.dispatcher import DispatchReservation, DispatchRoute
from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy.dialects.postgresql import dialect


@pytest.fixture
def ctx():
    route = DispatchRoute(
        id=uuid4(),
        provider_id=uuid4(),
        provider="mock",
        manifest_digest="a" * 64,
        external_model_id="fixture",
        manifest_version=2,
        estimated_cost=Decimal("1.5"),
        cost_unit="VENDOR",
        max_active_tasks=2,
    )
    generation_id = uuid4()
    result = DispatchReservation(
        generation_id=generation_id, attempt_id=uuid4(), account_id=uuid4()
    )
    lease = InstanceLease(
        instance_id=uuid4(),
        service_id=uuid4(),
        provider="mock",
        adapter_version="1",
        manifest_version=2,
        manifest_digest="a" * 64,
        ready=True,
    )
    repo, registry, catalog = AsyncMock(), AsyncMock(), AsyncMock()
    repo.due.return_value = (generation_id,)
    repo.routes.return_value = (route,)
    repo.reserve.return_value = result
    registry.ready.return_value = (lease,)
    catalog.authorize.return_value = True
    return SimpleNamespace(
        route=route,
        id=generation_id,
        result=result,
        lease=lease,
        repo=repo,
        registry=registry,
        catalog=catalog,
        service=Dispatcher(repository=repo, registry=registry, catalog=catalog),
    )


@pytest.mark.asyncio
async def test_ready_approved_route_reserved(ctx):
    assert await ctx.service.run_once() == (ctx.result,)
    ctx.repo.reserve.assert_awaited_once_with(generation_id=ctx.id, route=ctx.route)
    ctx.repo.defer.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("condition", ["offline", "wrong_manifest", "revoked", "draining", "busy"])
async def test_defer_without_an_eligible_worker_or_capacity(ctx, condition):
    if condition == "offline":
        ctx.registry.ready.return_value = ()
    if condition == "wrong_manifest":
        ctx.registry.ready.return_value = (ctx.lease.model_copy(update={"manifest_version": 3}),)
    if condition == "revoked":
        ctx.catalog.authorize.return_value = False
    if condition == "draining":
        ctx.registry.ready.return_value = (
            ctx.lease.model_copy(update={"ready": False, "draining": True}),
        )
    if condition == "busy":
        ctx.repo.reserve.return_value = None
    assert await ctx.service.run_once() == ()
    ctx.repo.defer.assert_awaited_once()
    if condition != "busy":
        ctx.repo.reserve.assert_not_called()


@pytest.mark.asyncio
async def test_registry_outage_does_not_dispatch(ctx):
    ctx.registry.ready.side_effect = RegistryUnavailable()
    with pytest.raises(DispatchUnavailable):
        await ctx.service.run_once()
    ctx.repo.reserve.assert_not_called()
    ctx.repo.defer.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "changed_route", "capacity", "expired"])
async def test_reservation_transaction_and_command(ctx, failure):
    route = ctx.route
    account, credential, model = uuid4(), uuid4(), uuid4()
    calls, transaction = [], []
    session = AsyncMock()
    generation = dict(
        id=ctx.id,
        model_id=model,
        operation="text-to-video",
        request_payload={"prompt": "fixture"},
        state_version=0,
    )

    def row(value):
        response = MagicMock()
        response.scalar_one_or_none.return_value = value
        response.scalar_one.return_value = value
        response.mappings.return_value.one_or_none.return_value = value
        return response

    async def execute(stmt, params):
        assert transaction == ["begin"]
        calls.append((stmt, dict(params)))
        results = {
            queries.DISPATCH_LOCK_GENERATION: generation,
            queries.DISPATCH_LOCK_PROVIDER: route.provider_id,
            queries.DISPATCH_LOCK_ROUTE: vars_route(
                replace(route, estimated_cost=Decimal("2")) if failure == "changed_route" else route
            ),
            queries.DISPATCH_PROVIDER_USAGE: 2 if failure == "capacity" else 0,
            queries.DISPATCH_SELECT_ACCOUNT: dict(id=account, credential_id=credential),
            queries.DISPATCH_RESERVE_ACCOUNT: account,
            queries.PROVIDER_ESTIMATE_OUTBOX: params.get("cost_event_id"),
            queries.DISPATCH_UPDATE_GENERATION: None if failure == "expired" else 1,
        }
        return row(results.get(stmt))

    from dataclasses import asdict as vars_route

    session.execute.side_effect = execute

    @asynccontextmanager
    async def tx():
        transaction.append("begin")
        try:
            yield session
        except BaseException:
            transaction.append("rollback")
            raise
        else:
            transaction.append("commit")

    repository = DispatchRepository(sessions=SimpleNamespace(transaction=tx))
    if failure == "expired":
        with pytest.raises(DispatchUnavailable):
            await repository.reserve(generation_id=ctx.id, route=route)
        assert transaction == ["begin", "rollback"]
        assert not any(s is queries.DISPATCH_OUTBOX for s, _ in calls)
        return
    result = await repository.reserve(generation_id=ctx.id, route=route)
    assert transaction == ["begin", "commit"]
    if failure:
        assert result is None
        assert not any(s is queries.DISPATCH_RESERVE_ACCOUNT for s, _ in calls)
        return
    assert result.account_id == account
    estimates = [p for s, p in calls if s is queries.PROVIDER_ESTIMATE_OUTBOX]
    assert len(estimates) == 1 and estimates[0]["attempt_id"] == result.attempt_id
    command = next(
        p for s, p in calls if s is queries.DISPATCH_OUTBOX and p["event_type"] == "attempt.submit"
    )
    parsed = SubmitCommand.model_validate(command["payload"])
    assert parsed.attempt_id == result.attempt_id and parsed.account_id == account
    assert parsed.payload.payload == {"prompt": "fixture"} and parsed.fence == 1
    assert command["id"] == parsed.message_id and command["routing_key"] == "generation.mock.v1"
    assert not any(
        "wallet" in str(s).lower() and "update" in str(s).lower().split("where")[0]
        for s, _ in calls
        if s is not queries.DISPATCH_LOCK_GENERATION
    )


def test_dispatch_sql_guards():
    lock = str(queries.DISPATCH_LOCK_GENERATION.compile(dialect=dialect()))
    account = str(queries.DISPATCH_SELECT_ACCOUNT.compile(dialect=dialect()))
    route = str(queries.DISPATCH_LOCK_ROUTE.compile(dialect=dialect()))
    assert "SKIP LOCKED" in lock and "wallet_holds" in lock and "NOT EXISTS" in lock
    assert "SKIP LOCKED" in account and "balance_checked_at" in account and "rate_limits" in account
    assert (
        "price_snapshot" in route
        and "requested_provider_id" in route
        and "route_dispatch_costs" in route
    )
