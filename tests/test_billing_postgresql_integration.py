"""Opt-in acceptance test: a disposable PostgreSQL database migrated to head.

Creates unique fixture rows, intentionally leaves them for ledger inspection.
Never point TEST_BILLING_DATABASE_URL at production or a shared database.
"""

import asyncio
import os
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.repositories.support_admin import SupportRepository
from ai_api.datasources.postgresql.uow import UnitOfWorkFactory
from ai_api.errors.billing import InsufficientCredits
from ai_api.services.billing import WalletService
from ai_api.services.outbox import OutboxRelay
from ai_api.types.dataclasses.outbox import OutboxMessage
from ai_api.types.dataclasses.wallet import WalletBalance
from ai_api.types.dtos.support_admin import GenerationQuery, SupportPageQuery, UserQuery
from ai_types.dtos.v1.analytics import BillingEvent
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_BILLING_DATABASE_URL"), reason="disposable PG not configured"
)
async def test_one_hundred_concurrent_holds_and_replay():
    engine = create_async_engine(
        os.environ["TEST_BILLING_DATABASE_URL"], pool_size=10, max_overflow=5
    )
    uow = UnitOfWorkFactory(sessions=PostgreSQLSessionFactory(engine=engine))
    user, wallet, model, price = (uuid4() for _ in range(4))
    generations = [uuid4() for _ in range(100)]
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO identity.user_accounts(id,email,role) VALUES (:id,:email,'admin')"
                ),
                {"id": user, "email": f"{user}@example.test"},
            )
            await conn.execute(
                text("INSERT INTO billing.user_wallets(id,user_id) VALUES (:id,:user)"),
                {"id": wallet, "user": user},
            )
            await conn.execute(
                text(
                    "INSERT INTO catalog.models(id,slug,display_name) VALUES (:id,:slug,'Fixture')"
                ),
                {"id": model, "slug": str(model)},
            )
            await conn.execute(
                text("""INSERT INTO billing.price_rules
                (id,model_id,operation,version,pricing,valid_from)
                VALUES (:id,:model,'text-to-video',1,'{}',now())"""),
                {"id": price, "model": model},
            )
            await conn.execute(
                text("""INSERT INTO generation.generations
                (id,user_id,model_id,operation,request_payload,request_hash,idempotency_key,
                 status,price_rule_id,quoted_price,price_snapshot,deadline_at)
                VALUES (:id,:user,:model,'text-to-video','{}',:hash,:key,'queued',:price,10,
                    '{}',now()+interval '1 hour')"""),
                [
                    {
                        "id": gen,
                        "user": user,
                        "model": model,
                        "hash": b"fixture",
                        "key": str(gen),
                        "price": price,
                    }
                    for gen in generations
                ],
            )
        async with uow.open() as tx:
            await WalletService(transaction=tx).adjust(
                actor_id=user, user_id=user, amount=100, reason="test credit", key=str(uuid4())
            )

        async def reserve(gen):
            try:
                async with uow.open() as tx:
                    return await WalletService(transaction=tx).reserve(
                        user_id=user, generation_id=gen
                    )
            except InsufficientCredits:
                return None

        results = await asyncio.gather(*(reserve(gen) for gen in generations))
        successes = [entry for entry in results if entry is not None]
        assert len(successes) == 10
        assert await reserve(successes[0].generation_id) == successes[0]
        async with uow.open() as tx:
            current = await tx.wallets.get(user)
            assert current is not None and current.balance == WalletBalance(0, 100)
            rows = await tx.ledger.history(wallet_id=wallet, cursor=None, limit=101)
            assert len(rows) == 11
            assert sum(row.delta_available for row in rows) == 0
            assert sum(row.delta_reserved for row in rows) == 100
        # Exercise actual support projections as the normal scoped Gateway role.
        core = create_async_engine(
            URL.create(
                "postgresql+asyncpg",
                username=os.environ["POSTGRES_CORE_USER"],
                password=os.environ["POSTGRES_CORE_PASSWORD"],
                host=os.environ["POSTGRES_HOST"],
                database=os.environ["POSTGRES_DB"],
            )
        )
        try:
            support = SupportRepository(sessions=PostgreSQLSessionFactory(engine=core))
            users = await support.users(UserQuery(email=f"{user}@EXAMPLE.TEST"))
            assert len(users) == 1 and users[0]["id"] == user
            assert set(users[0]) == {"id", "email", "role", "status", "created_at"}
            first_page = await support.generations(GenerationQuery(user_id=user, limit=10))
            assert len(first_page) == 11  # one sentinel for the cursor
            cursor = first_page[9]
            second_page = await support.generations(
                GenerationQuery(
                    user_id=user, limit=10, before_at=cursor["created_at"], before_id=cursor["id"]
                )
            )
            assert not {item["id"] for item in first_page[:10]} & {
                item["id"] for item in second_page
            }
            assert "request_payload" not in first_page[0]
            wallet_result = await support.wallet(user, SupportPageQuery(limit=5))
            assert wallet_result is not None
            wallet_data, entries = wallet_result
            assert wallet_data["available_balance"] == 0
            assert wallet_data["reserved_balance"] == 100
            assert len(entries) == 6
            assert "reason" not in entries[0] and "operation_key" not in entries[0]
        finally:
            await core.dispose()
        # Validate the exact durable ledger projection, not a reconstructed balance.
        async with engine.connect() as conn:
            outbox = (
                await conn.execute(
                    text("""
                        SELECT id, aggregate_id, event_type, exchange_name, routing_key,
                               payload, created_at
                        FROM integration.outbox WHERE aggregate_id=:wallet
                        AND event_type='billing.ledger.recorded'
                    """),
                    {"wallet": wallet},
                )
            ).mappings().all()
            facts = [
                BillingEvent.model_validate_json(OutboxRelay._body(OutboxMessage(**dict(item))))
                for item in outbox
            ]
            assert {fact.event_id for fact in facts} == {entry.id for entry in rows}
            assert len(facts) == len(rows) == 11
            expected = {entry.id: entry for entry in rows}
            for fact in facts:
                entry = expected[fact.event_id]
                assert fact.occurred_at == entry.created_at
                assert fact.wallet_id == wallet and fact.user_ref == user
                assert fact.unit == "CREDIT"
                assert fact.delta_available == entry.delta_available
                assert fact.delta_reserved == entry.delta_reserved
                assert fact.available_after == entry.balance.available
                assert fact.reserved_after == entry.balance.reserved
            assert all("reason" not in item["payload"] for item in outbox)
            assert all("operation_key" not in item["payload"] for item in outbox)
        # Simulate failure after financial writes; the entire transaction must roll back.
        with pytest.raises(RuntimeError, match="rollback fixture"):
            async with uow.open() as tx:
                await WalletService(transaction=tx).adjust(
                    actor_id=user,
                    user_id=user,
                    amount=5,
                    reason="rollback fixture",
                    key=str(uuid4()),
                )
                raise RuntimeError("rollback fixture")
        async with uow.open() as tx:
            current = await tx.wallets.get(user)
            assert current is not None and current.balance == WalletBalance(0, 100)
            assert len(await tx.ledger.history(wallet_id=wallet, cursor=None, limit=101)) == 11
        async with engine.connect() as conn:
            assert (
                await conn.execute(
                    text("SELECT count(*) FROM integration.outbox WHERE aggregate_id=:wallet"),
                    {"wallet": wallet},
                )
            ).scalar_one() == 11
    finally:
        await engine.dispose()
