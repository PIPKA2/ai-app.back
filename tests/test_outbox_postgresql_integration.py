"""Run only against an isolated, migrated test DB with an empty outbox."""

import asyncio
import os
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.repositories.outbox import OutboxRepository
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_OUTBOX_DATABASE_URL"), reason="isolated outbox PG not configured"
)
async def test_parallel_claims_expiry_and_compare_and_set():
    engine = create_async_engine(os.environ["TEST_OUTBOX_DATABASE_URL"])
    repo = OutboxRepository(sessions=PostgreSQLSessionFactory(engine=engine))
    ids = [uuid4() for _ in range(6)]
    try:
        async with engine.begin() as conn:
            # This test must never claim actual messages from a shared database.
            assert (
                await conn.execute(text("SELECT count(*) FROM integration.outbox"))
            ).scalar_one() == 0
            for id_ in ids:
                await conn.execute(
                    text("""INSERT INTO integration.outbox
                    (id,event_type,aggregate_id,exchange_name,routing_key,payload)
                    VALUES (:id,'generation.created',:id,'generation.events.v1',
                        'generation.created','{}')"""),
                    {"id": id_},
                )
        claims = await asyncio.gather(*(repo.claim() for _ in ids))
        assert all(claim is not None for claim in claims)
        assert {claim.id for claim in claims} == set(ids)
        assert await repo.claim() is None
        first, *rest = claims
        assert first is not None
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE integration.outbox SET lease_until=now()-interval '1 second' WHERE "
                    "id=:id"
                ),
                {"id": first.id},
            )
        second = await repo.claim()
        assert second is not None and second.id == first.id
        assert second.lease_token != first.lease_token and second.publish_attempts == 2
        assert not await repo.confirm(lease=first)
        assert not await repo.defer(lease=first, delay=5)
        assert await repo.confirm(lease=second)
        assert not await repo.confirm(lease=second)
        for claim in rest:
            assert claim is not None
            assert await repo.defer(lease=claim, delay=300)
        assert await repo.claim() is None
        async with engine.connect() as conn:
            counts = (
                await conn.execute(
                    text("""SELECT count(*) FILTER (WHERE published_at IS NOT NULL),
                count(*) FILTER (WHERE available_at > now() AND lease_token IS NULL AND
                    published_at IS NULL)
                FROM integration.outbox""")
                )
            ).one()
            assert counts == (1, 5)
    finally:
        try:
            async with engine.begin() as conn:
                for id_ in ids:
                    await conn.execute(
                        text("DELETE FROM integration.outbox WHERE id=:id"), {"id": id_}
                    )
        finally:
            await engine.dispose()
