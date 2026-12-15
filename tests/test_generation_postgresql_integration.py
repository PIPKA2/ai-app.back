"""Opt-in, disposable PostgreSQL migrated to head. Fake registry, real admission transaction."""

import asyncio
import json
import os
from dataclasses import replace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.uow import UnitOfWorkFactory
from ai_api.errors.billing import InsufficientCredits
from ai_api.errors.generation import GenerationConflict, GenerationUnavailable
from ai_api.services.billing import WalletService
from ai_api.services.generation import GenerationService
from ai_api.types.dataclasses.generation import GenerationRequest
from ai_api.types.dataclasses.wallet import WalletBalance
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_BILLING_DATABASE_URL"), reason="disposable PG not configured"
)
async def test_generation_admission_replay_and_rollback():
    engine = create_async_engine(os.environ["TEST_BILLING_DATABASE_URL"])
    uow = UnitOfWorkFactory(sessions=PostgreSQLSessionFactory(engine=engine))
    user, wallet, model, price, provider, route, account, credential, identity = (
        uuid4() for _ in range(9)
    )
    slug = f"test-{provider.hex}"
    model_slug = f"test-{model.hex}"
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"prompt": {"type": "string"}},
        "required": ["prompt"],
    }
    manifest = {
        "provider": slug,
        "protocol_version": 1,
        "manifest_version": 1,
        "models": [
            {
                "external_model_id": "fixture",
                "operation": "text-to-video",
                "input_schema": schema,
                "output_schema": {},
            }
        ],
    }
    params = dict(
        user=user,
        wallet=wallet,
        model=model,
        price=price,
        provider=provider,
        route=route,
        account=account,
        credential=credential,
        identity=identity,
        slug=slug,
        model_slug=model_slug,
        email=f"{user}@example.test",
        schema=json.dumps(schema),
        pricing=json.dumps({"credits": 30}),
        manifest=json.dumps(manifest),
        digest="a" * 64,
        nonce=b"\x00" * 12,
        ciphertext=b"test-fixture-not-a-secret",
    )
    try:
        async with engine.begin() as conn:
            statements = (
                "INSERT INTO identity.user_accounts(id,email,role) VALUES (:user,:email,'admin')",
                "INSERT INTO billing.user_wallets(id,user_id) VALUES (:wallet,:user)",
                "INSERT INTO providers.providers(id,slug,display_name,enabled) VALUES "
                "(:provider,:slug,'Fixture',true)",
                "INSERT INTO catalog.models(id,slug,display_name) VALUES "
                "(:model,:model_slug,'Fixture')",
                "INSERT INTO security.service_identities(id,provider_id,name,workload_subject) "
                "VALUES (:identity,:provider,'Fixture',:slug)",
                "INSERT INTO "
                "catalog.provider_manifests(provider_id,manifest_version,manifest_digest,"
                "manifest,discovered_by) VALUES (:provider,1,:digest,CAST(:manifest AS "
                "jsonb),:identity)",
                "INSERT INTO "
                "catalog.provider_models(id,provider_id,model_id,external_model_id,operation,"
                "input_schema,output_schema,enabled,manifest_version) VALUES "
                "(:route,:provider,:model,'fixture','text-to-video',CAST(:schema AS "
                "jsonb),'{}',true,1)",
                "INSERT INTO "
                "billing.price_rules(id,model_id,operation,version,pricing,valid_from) VALUES "
                "(:price,:model,'text-to-video',1,CAST(:pricing AS jsonb),now())",
                "INSERT INTO providers.provider_accounts(id,provider_id,label,status) VALUES "
                "(:account,:provider,'Fixture','active')",
                "INSERT INTO "
                "security.provider_credentials(id,account_id,auth_type,version,ciphertext,nonce,"
                "wrapped_dek,kek_id,status) VALUES "
                "(:credential,:account,'api_key',1,:ciphertext,:nonce,:ciphertext,'fixture',"
                "'active')",
                "INSERT INTO "
                "providers.account_model_access(account_id,provider_model_id,provider_id) "
                "VALUES (:account,:route,:provider)",
            )
            for statement in statements:
                await conn.execute(text(statement), params)
        async with uow.open() as tx:
            await WalletService(transaction=tx).adjust(
                actor_id=user, user_id=user, amount=50, reason="test credit", key=str(uuid4())
            )
        registry, catalog = AsyncMock(), AsyncMock()
        registry.ready.return_value = (
            InstanceLease(
                instance_id=uuid4(),
                service_id=identity,
                provider=slug,
                adapter_version="1",
                manifest_version=1,
                manifest_digest="a" * 64,
                ready=True,
            ),
        )
        catalog.authorize.return_value = True
        service = GenerationService(uow=uow, registry=registry, registry_catalog=catalog)
        request = GenerationRequest(
            model=model_slug,
            operation="text-to-video",
            provider=slug,
            payload={"prompt": "fixture"},
        )
        quote = await service.quote(request)
        assert quote.credits == 30

        async def submit(key):
            return await service.create(
                user_id=user, request=request, key=key, price_rule_id=price, credits=30
            )

        registry.ready.return_value = ()
        with pytest.raises(GenerationUnavailable):
            await submit("offline-key")
        async with uow.open() as tx:
            assert (await tx.wallets.get(user)).balance == WalletBalance(50, 0)
            assert await tx.generations.by_key(user_id=user, key="offline-key") is None
        registry.ready.return_value = (
            InstanceLease(
                instance_id=uuid4(),
                service_id=identity,
                provider=slug,
                adapter_version="1",
                manifest_version=1,
                manifest_digest="a" * 64,
                ready=True,
            ),
        )
        results = await asyncio.gather(*(submit("same-key") for _ in range(100)))
        first = results[0]
        assert {result.id for result in results} == {first.id}
        with pytest.raises(GenerationConflict):
            await service.create(
                user_id=user,
                request=replace(request, payload={"prompt": "different fixture"}),
                key="same-key",
                price_rule_id=price,
                credits=30,
            )
        # Committed replay is independent of provider availability.
        registry.ready.return_value = ()
        assert (await submit("same-key")).id == first.id
        registry.ready.return_value = (
            InstanceLease(
                instance_id=uuid4(),
                service_id=identity,
                provider=slug,
                adapter_version="1",
                manifest_version=1,
                manifest_digest="a" * 64,
                ready=True,
            ),
        )
        with pytest.raises(InsufficientCredits):
            await submit("different-key")
        async with uow.open() as tx:
            assert (await tx.wallets.get(user)).balance == WalletBalance(20, 30)
            assert await tx.generations.by_key(user_id=user, key="different-key") is None
        async with engine.connect() as conn:
            for table, column in [
                ("generation.generation_events", "generation_id"),
                ("integration.outbox", "aggregate_id"),
                ("billing.wallet_holds", "generation_id"),
                ("billing.wallet_ledger", "generation_id"),
            ]:
                # Fixed fixture identifiers only, not user-supplied SQL.
                count = (
                    await conn.execute(
                        text(f"SELECT count(*) FROM {table} WHERE {column} = :id"), {"id": first.id}
                    )
                ).scalar_one()
                assert count == 1
    finally:
        await engine.dispose()
