"""Live PostgreSQL observation fencing and transactional analytics."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.services.outbox import OutboxRelay
from ai_api.types.dataclasses.outbox import OutboxMessage
from ai_types.dtos.v1.analytics import ProviderHealthEvent
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_OUTBOX_DATABASE_URL"), reason="disposable PostgreSQL not configured"
)
async def test_health_fact_fenced_and_no_stale_balance():
    engine = create_async_engine(os.environ["TEST_OUTBOX_DATABASE_URL"])
    provider, account, credential = uuid4(), uuid4(), uuid4()
    observed, rejected, unavailable = uuid4(), uuid4(), uuid4()
    at = datetime.now(UTC) - timedelta(minutes=1)
    params = {
        "provider": provider,
        "account": account,
        "credential": credential,
        "at": at,
        "cipher": b"fixture",
        "nonce": b"\x00" * 12,
    }
    try:
        async with engine.connect() as conn:
            tx = await conn.begin()
            try:
                await conn.execute(
                    text("""
                        INSERT INTO providers.providers(id,slug,display_name,enabled)
                        VALUES (:provider,'mock','Fixture',true)
                    """),
                    params,
                )
                await conn.execute(
                    text("""
                        INSERT INTO providers.provider_accounts(id,provider_id,label,updated_at)
                        VALUES (:account,:provider,'Fixture',:at)
                    """),
                    params,
                )
                await conn.execute(
                    text("""
                        INSERT INTO security.provider_credentials
                            (id,account_id,auth_type,version,ciphertext,nonce,wrapped_dek,kek_id,
                             status)
                        VALUES (:credential,:account,'api_key',1,:cipher,:nonce,:cipher,
                                'fixture','active')
                    """),
                    params,
                )
                record = {
                    "account_id": account,
                    "credential_id": credential,
                    "updated_at": at,
                    "available": True,
                    "balance": 100,
                    "unit": "MOCK_CREDIT",
                    "cooldown": 0,
                }
                assert (
                    await conn.execute(
                        queries.MOCK_HEALTH_RECORD, {**record, "event_id": observed}
                    )
                ).scalar_one() == account
                assert (
                    await conn.execute(
                        queries.MOCK_HEALTH_RECORD, {**record, "event_id": rejected}
                    )
                ).scalar_one_or_none() is None
                current = (
                    await conn.execute(
                        text("SELECT updated_at FROM providers.provider_accounts WHERE id=:id"),
                        {"id": account},
                    )
                ).scalar_one()
                assert (
                    await conn.execute(
                        queries.MOCK_HEALTH_RECORD,
                        {
                            **record,
                            "event_id": unavailable,
                            "updated_at": current,
                            "available": False,
                            "cooldown": 60,
                        },
                    )
                ).scalar_one() == account
                rows = (
                    await conn.execute(
                        text("""
                            SELECT id,aggregate_id,event_type,exchange_name,routing_key,
                                   payload,created_at
                            FROM integration.outbox WHERE aggregate_id=:account
                        """),
                        params,
                    )
                ).mappings().all()
                facts = {
                    item["id"]: ProviderHealthEvent.model_validate_json(
                        OutboxRelay._body(OutboxMessage(**dict(item)))
                    )
                    for item in rows
                }
                assert set(facts) == {observed, unavailable}
                assert facts[observed].balance == 100
                assert facts[observed].unit == "MOCK_CREDIT"
                assert facts[unavailable].available is False
                assert facts[unavailable].balance is None
                assert facts[unavailable].unit is None
                assert facts[unavailable].cooldown_until is not None
            finally:
                await tx.rollback()
        async with engine.connect() as conn:
            assert (
                await conn.execute(
                    text("SELECT count(*) FROM integration.outbox WHERE aggregate_id=:account"),
                    params,
                )
            ).scalar_one() == 0
    finally:
        await engine.dispose()
