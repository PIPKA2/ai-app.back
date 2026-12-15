"""Live read-only historical ledger projection with stable wire identity."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.analytics_replay import AnalyticsReplayRepository
from ai_api.services.analytics_replay import AnalyticsReplay
from ai_api.services.outbox import OutboxRelay
from ai_api.types.dataclasses.outbox import OutboxMessage
from ai_infra.analytics_queries import LEDGER_RECONCILIATION_SOURCE
from ai_types.dtos.v1.analytics import BillingEvent
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_OUTBOX_DATABASE_URL"), reason="disposable PostgreSQL not configured"
)
async def test_legacy_ledger_matches_live_projection_without_mutating_source():
    engine = create_async_engine(os.environ["TEST_OUTBOX_DATABASE_URL"])
    user, wallet, ledger = uuid4(), uuid4(), uuid4()
    at = datetime.now(UTC) - timedelta(hours=1)
    params = {"user": user, "wallet": wallet, "ledger": ledger, "at": at}
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO identity.user_accounts(id,email,role) "
                    "VALUES (:user,:email,'admin')"
                ),
                {**params, "email": f"{user}@example.test"},
            )
            await conn.execute(
                text("""
                    INSERT INTO billing.user_wallets(id,user_id,available_balance)
                    VALUES (:wallet,:user,50)
                """),
                params,
            )
            await conn.execute(
                text("""
                    INSERT INTO billing.wallet_ledger
                        (id,wallet_id,user_id,entry_type,delta_available,delta_reserved,
                         available_after,reserved_after,operation_key,created_at,actor_id,reason)
                    VALUES (:ledger,:wallet,:user,'adjustment',50,0,50,0,
                            :key,:at,:user,'private fixture')
                """),
                {**params, "key": str(ledger)},
            )
        repository = AnalyticsReplayRepository(
            sessions=PostgreSQLSessionFactory(engine=engine), legacy_ledger=True
        )
        bounds = dict(start=at - timedelta(seconds=1), end=at + timedelta(seconds=1), limit=10)
        (old,) = await repository.page(**bounds, after=None)
        fact = BillingEvent.model_validate_json(OutboxRelay._body(old))
        assert fact.event_id == ledger and fact.wallet_id == wallet and fact.user_ref == user
        assert fact.occurred_at == at and fact.delta_available == 50
        assert "reason" not in old.payload
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            projected = (
                await conn.execute(
                    text(LEDGER_RECONCILIATION_SOURCE),
                    {"start": bounds["start"], "end": bounds["end"], "limit": 11},
                )
            ).mappings().all()
            assert len(projected) == 1
            assert projected[0]["id"] == ledger
            assert projected[0]["created_at"] == at
            assert projected[0]["payload"] == old.payload
        dry = await AnalyticsReplay(repository=repository, publisher=None).run(**bounds)
        assert (dry.inspected, dry.confirmed, dry.truncated) == (1, 0, False)
        async with engine.begin() as conn:
            # Dry-run leaves source ledger, balance and outbox unchanged.
            assert (
                await conn.execute(
                    text("SELECT count(*) FROM integration.outbox WHERE id=:ledger"), params
                )
            ).scalar_one() == 0
            assert (
                await conn.execute(
                    text("SELECT available_balance FROM billing.user_wallets WHERE id=:wallet"),
                    params,
                )
            ).scalar_one() == 50
            # Verify that a live event for the same historical row has the exact same bytes.
            await conn.execute(queries.LEDGER_ANALYTICS_OUTBOX, {"ledger_id": ledger})
            live = (
                await conn.execute(
                    text("""
                        SELECT id,aggregate_id,event_type,exchange_name,routing_key,payload,
                               created_at FROM integration.outbox WHERE id=:ledger
                    """),
                    params,
                )
            ).mappings().one()
            assert OutboxRelay._body(OutboxMessage(**dict(live))) == OutboxRelay._body(old)
        assert await repository.page(**bounds, after=None) == ()
        source_params = {"start": bounds["start"], "end": bounds["end"], "limit": 11}
        async with engine.begin() as conn:
            # Pending outbox is excluded from both reconciliation sources.
            pending = (
                await conn.execute(text(LEDGER_RECONCILIATION_SOURCE), source_params)
            ).mappings().all()
            assert pending == []
            await conn.execute(
                text("UPDATE integration.outbox SET published_at=now() WHERE id=:ledger"),
                params,
            )
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            published = (
                await conn.execute(text(LEDGER_RECONCILIATION_SOURCE), source_params)
            ).mappings().all()
            assert len(published) == 1
            assert published[0]["id"] == ledger
            assert published[0]["created_at"] == at
            assert published[0]["payload"] == old.payload
    finally:
        try:
            async with engine.begin() as conn:
                for stmt in (
                    "DELETE FROM integration.outbox WHERE id=:ledger",
                    "DELETE FROM billing.wallet_ledger WHERE id=:ledger",
                    "DELETE FROM billing.user_wallets WHERE id=:wallet",
                    "DELETE FROM identity.user_accounts WHERE id=:user",
                ):
                    await conn.execute(text(stmt), params)
        finally:
            await engine.dispose()
