from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.errors.billing import InsufficientCredits
from ai_api.errors.generation import (
    GenerationConflict,
    GenerationUnavailable,
    InvalidGeneration,
    QuoteChanged,
)
from ai_api.errors.identity import PermissionDenied, ResourceNotFound
from ai_api.errors.registry import RegistryUnavailable
from ai_api.services.generation import GenerationService
from ai_api.types.dataclasses.billing import GenerationCharge, WalletSnapshot
from ai_api.types.dataclasses.generation import (
    CatalogRoute,
    GenerationCursor,
    GenerationRecord,
    GenerationRequest,
)
from ai_api.types.dataclasses.uow import UnitOfWork
from ai_api.types.dataclasses.wallet import WalletBalance
from ai_api.types.enums.generation import GenerationStatus
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy.dialects.postgresql import dialect


@pytest.fixture
def ctx():
    user_id, wallet_id = uuid4(), uuid4()
    route = CatalogRoute(
        id=uuid4(),
        model_id=uuid4(),
        model_slug="test-model",
        model_name="Test model",
        provider_id=uuid4(),
        provider="mock",
        provider_name="Mock",
        operation="text-to-video",
        manifest_digest="a" * 64,
        input_schema={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "prompt": {"type": "string", "maxLength": 100},
                "duration": {"type": "integer", "minimum": 1},
            },
            "required": ["prompt"],
        },
        price_rule_id=uuid4(),
        price_version=1,
        pricing={"credits": 30},
        valid_until=None,
    )
    req = GenerationRequest(
        model=route.model_slug,
        operation=route.operation,
        provider=None,
        payload={"prompt": "Sunset", "duration": 5},
    )
    tx = UnitOfWork(
        api_keys=AsyncMock(),
        users=AsyncMock(),
        wallets=AsyncMock(),
        subscriptions=AsyncMock(),
        provider_accounts=AsyncMock(),
        ledger=AsyncMock(),
        holds=AsyncMock(),
        generation_charges=AsyncMock(),
        generations=AsyncMock(),
    )
    tx.generations.catalog.return_value = (route,)
    tx.generations.by_key.return_value = None
    tx.users.get.return_value = SimpleNamespace(status="active")
    tx.wallets.get.return_value = WalletSnapshot(
        id=wallet_id, user_id=user_id, unit="CREDIT", balance=WalletBalance(100), version=0
    )
    tx.holds.get.return_value = None
    tx.ledger.find.return_value = None

    async def charge(*, generation_id, user_id):
        return GenerationCharge(
            id=generation_id, user_id=user_id, quoted_price=30, status=GenerationStatus.QUEUED
        )

    tx.generation_charges.lock.side_effect = charge
    active = False
    events = []

    @asynccontextmanager
    async def open_tx():
        nonlocal active
        assert not active
        active = True
        events.append("begin")
        try:
            yield tx
        except BaseException:
            events.append("rollback")
            raise
        else:
            events.append("commit")
        finally:
            active = False

    registry, catalog = AsyncMock(), AsyncMock()

    async def ready(**kwargs):
        assert not active  # never network I/O under wallet lock
        assert kwargs == {"provider": "mock", "manifest_digest": "a" * 64}
        return (
            InstanceLease(
                instance_id=uuid4(),
                service_id=uuid4(),
                provider="mock",
                adapter_version="1",
                manifest_version=1,
                manifest_digest="a" * 64,
                ready=True,
            ),
        )

    registry.ready.side_effect = ready

    async def authorize(identity):
        assert not active
        assert identity.provider_id == route.provider_id
        return True

    catalog.authorize.side_effect = authorize
    service = GenerationService(
        uow=SimpleNamespace(open=open_tx), registry=registry, registry_catalog=catalog
    )
    return SimpleNamespace(
        tx=tx,
        events=events,
        req=req,
        route=route,
        user_id=user_id,
        service=service,
        registry=registry,
        catalog=catalog,
    )


async def create(ctx, **overrides):
    args = dict(
        user_id=ctx.user_id,
        request=ctx.req,
        key="request-1",
        price_rule_id=ctx.route.price_rule_id,
        credits=30,
    )
    return await ctx.service.create(**{**args, **overrides})


@pytest.mark.asyncio
async def test_quote_and_atomic_admission(ctx):
    quote = await ctx.service.quote(ctx.req)
    assert quote.credits == 30 and quote.routes == (ctx.route,)
    record = await create(ctx)
    assert record.status == GenerationStatus.QUEUED and record.quoted_price == 30
    assert record.deadline_at > record.created_at
    ctx.tx.users.get.assert_awaited_once_with(ctx.user_id, for_update=True)
    ctx.tx.generations.create.assert_awaited_once()
    assert ctx.tx.generations.create.call_args.kwargs["record"] == record
    ctx.tx.holds.create.assert_awaited_once()
    entry = ctx.tx.ledger.append.call_args.args[0]
    assert entry.balance == WalletBalance(70, 30)
    ctx.tx.generations.created_event.assert_awaited_once_with(record)
    assert ctx.events[-1] == "commit"


@pytest.mark.asyncio
async def test_replay_before_catalog_and_redis(ctx):
    digest = ctx.service._hash(ctx.req, rule_id=ctx.route.price_rule_id, credits=30)
    previous = GenerationRecord(
        id=uuid4(),
        user_id=ctx.user_id,
        model_id=ctx.route.model_id,
        operation=ctx.req.operation,
        requested_provider_id=None,
        price_rule_id=ctx.route.price_rule_id,
        quoted_price=30,
        status=GenerationStatus.COMPLETED,
        created_at=datetime.now(UTC),
        deadline_at=datetime.now(UTC) + timedelta(hours=1),
        request_hash=digest,
    )
    ctx.tx.generations.by_key.return_value = previous
    ctx.registry.ready.side_effect = RegistryUnavailable()
    assert await create(ctx) == previous
    ctx.tx.generations.catalog.assert_not_awaited()
    ctx.registry.ready.assert_not_awaited()
    ctx.tx.holds.create.assert_not_awaited()
    with pytest.raises(GenerationConflict):
        await create(ctx, request=replace(ctx.req, payload={"prompt": "Different"}))


@pytest.mark.asyncio
async def test_concurrent_replay_inside_lock(ctx):
    previous = GenerationRecord(
        id=uuid4(),
        user_id=ctx.user_id,
        model_id=ctx.route.model_id,
        operation=ctx.req.operation,
        requested_provider_id=None,
        price_rule_id=ctx.route.price_rule_id,
        quoted_price=30,
        status=GenerationStatus.QUEUED,
        created_at=datetime.now(UTC),
        deadline_at=datetime.now(UTC) + timedelta(hours=1),
        request_hash=ctx.service._hash(ctx.req, rule_id=ctx.route.price_rule_id, credits=30),
    )
    ctx.tx.generations.by_key.side_effect = [None, previous]
    assert await create(ctx) == previous
    ctx.tx.generations.create.assert_not_awaited()
    ctx.tx.holds.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_ready_worker_and_revoked_service(ctx):
    ctx.catalog.authorize.side_effect = None
    ctx.catalog.authorize.return_value = False
    with pytest.raises(GenerationUnavailable):
        await create(ctx)
    ctx.registry.ready.side_effect = RegistryUnavailable()
    with pytest.raises(GenerationUnavailable):
        await create(ctx)
    ctx.tx.generations.create.assert_not_awaited()
    ctx.tx.holds.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_price_changes_and_overlap(ctx):
    with pytest.raises(QuoteChanged):
        await create(ctx, credits=31)
    updated = replace(ctx.route, price_rule_id=uuid4(), price_version=2, pricing={"credits": 50})
    ctx.tx.generations.catalog.side_effect = [(ctx.route,), (updated,)]
    with pytest.raises(QuoteChanged):
        await create(ctx)
    ctx.tx.generations.catalog.side_effect = None
    ctx.tx.generations.catalog.return_value = (ctx.route, updated)
    with pytest.raises(GenerationUnavailable):
        await ctx.service.quote(ctx.req)
    ctx.tx.generations.create.assert_not_awaited()
    ctx.tx.holds.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_insufficient_balance_rolls_back_and_no_event(ctx):
    ctx.tx.wallets.get.return_value = replace(
        ctx.tx.wallets.get.return_value, balance=WalletBalance(10)
    )
    with pytest.raises(InsufficientCredits):
        await create(ctx)
    ctx.tx.generations.create.assert_awaited_once()
    ctx.tx.holds.create.assert_not_awaited()
    ctx.tx.generations.created_event.assert_not_awaited()
    assert ctx.events[-1] == "rollback"


@pytest.mark.asyncio
async def test_suspended_user_cannot_admit(ctx):
    ctx.tx.users.get.return_value = SimpleNamespace(status="suspended")
    with pytest.raises(PermissionDenied):
        await create(ctx)
    ctx.tx.generations.create.assert_not_awaited()


@pytest.mark.parametrize(
    "payload",
    [
        {"prompt": "x", "duration": True},
        {"prompt": "x", "asset_id": "x"},
        {"prompt": "x", "duration": float("nan")},
        {"prompt": " "},
        {"prompt": "x", "duration": [1]},
        {"prompt": "x", "duration": 0},
    ],
)
@pytest.mark.asyncio
async def test_invalid_payload(ctx, payload):
    with pytest.raises(InvalidGeneration):
        await ctx.service.quote(replace(ctx.req, payload=payload))
    ctx.registry.ready.assert_not_awaited()


@pytest.mark.asyncio
async def test_schema_references_forbidden(ctx):
    schema = {**ctx.route.input_schema, "$ref": "https://example.invalid/schema"}
    ctx.tx.generations.catalog.return_value = (replace(ctx.route, input_schema=schema),)
    with pytest.raises(InvalidGeneration):
        await ctx.service.quote(ctx.req)
    ctx.registry.ready.assert_not_awaited()


@pytest.mark.asyncio
async def test_history_and_tenant_lookup(ctx):
    ctx.tx.generations.get.return_value = None
    other = uuid4()
    with pytest.raises(ResourceNotFound):
        await ctx.service.get(user_id=ctx.user_id, generation_id=other)
    ctx.tx.generations.get.assert_awaited_once_with(user_id=ctx.user_id, generation_id=other)
    ctx.tx.generations.history.return_value = ()
    cursor = GenerationCursor(created_at=datetime.now(UTC), id=uuid4())
    assert await ctx.service.history(user_id=ctx.user_id, cursor=cursor, limit=10) == ()
    ctx.tx.generations.history.assert_awaited_once_with(
        user_id=ctx.user_id, cursor=cursor, limit=11
    )
    with pytest.raises(InvalidGeneration):
        await ctx.service.history(
            user_id=ctx.user_id, cursor=replace(cursor, created_at=datetime.now()), limit=10
        )


def test_admission_queries_are_bound_and_tenant_scoped():
    for stmt in (queries.GENERATION_BY_ID, queries.GENERATION_BY_KEY, queries.GENERATION_HISTORY):
        assert "user_id = %(user_id)s" in str(stmt.compile(dialect=dialect()))
    assert "FOR UPDATE" in str(queries.GENERATION_LIMITS)
    assert "jsonb_array_elements" in str(queries.GENERATION_CATALOG)
    assert {"payload", "price_snapshot"} <= set(
        queries.INSERT_GENERATION.compile(dialect=dialect()).params
    )
