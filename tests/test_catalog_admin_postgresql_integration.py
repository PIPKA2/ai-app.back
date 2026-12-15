"""Opt-in disposable migrated PostgreSQL: route versions and serialized prices."""

import asyncio
import os
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.repositories.catalog_admin import CatalogAdminRepository
from ai_api.datasources.postgresql.repositories.registry import RegistryCatalogRepository
from ai_api.services.catalog_admin import CatalogAdminService
from ai_api.services.registry import manifest_digest
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.enums.catalog_admin import CatalogResource
from ai_types.dtos.v1.manifest import ModelCapability, ProviderManifest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_BILLING_DATABASE_URL"), reason="disposable PG not configured"
)
async def test_versioned_routes_and_concurrent_price_publication():
    engine = create_async_engine(os.environ["TEST_BILLING_DATABASE_URL"])
    sessions = PostgreSQLSessionFactory(engine=engine)
    service = CatalogAdminService(catalog=CatalogAdminRepository(sessions=sessions))
    user_id = uuid4()
    user = UserAccount(id=user_id, email=f"{user_id}@example.test", role="admin", status="active")
    actor = AuthenticatedUser(
        user=user, session=SessionIdentity(user_id=user_id, session_id=uuid4(), auth_version=0)
    )
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO identity.user_accounts(id,email,role) VALUES (:id,:email,'admin')"
                ),
                {"id": user_id, "email": user.email},
            )
        slug = f"test-{uuid4().hex}"
        provider = await service.create(
            actor=actor, resource=CatalogResource.PROVIDER, slug=slug, display_name="Test"
        )
        model = await service.create(
            actor=actor, resource=CatalogResource.MODEL, slug=slug, display_name="Test"
        )
        assert not provider.enabled and not model.enabled
        identity = ServiceIdentity(id=uuid4(), provider_id=provider.id, provider=slug)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO "
                    "security.service_identities(id,provider_id,name,workload_subject) VALUES "
                    "(:id,:provider,'Fixture',:subject)"
                ),
                {"id": identity.id, "provider": provider.id, "subject": slug},
            )
        discovery = RegistryCatalogRepository(sessions=sessions)
        capability = ModelCapability(
            external_model_id="fixture",
            operation="text-to-video",
            input_schema={
                "type": "object",
                "properties": {"prompt": {"type": "string"}},
                "required": ["prompt"],
                "additionalProperties": False,
            },
            output_schema={},
        )
        route_ids = []
        for version in (1, 2):
            manifest = ProviderManifest(
                provider=slug, protocol_version=1, manifest_version=version, models=(capability,)
            )
            await discovery.discover(
                identity=identity, manifest=manifest, digest=manifest_digest(manifest)
            )
            route = await service.approve(
                actor=actor,
                provider_id=provider.id,
                model_id=model.id,
                manifest_version=version,
                external_model_id="fixture",
                operation="text-to-video",
            )
            route_ids.append(route.id)
            assert not route.enabled
        assert route_ids[0] != route_ids[1]

        async def publish(credits):
            return await service.publish_price(
                actor=actor, model_id=model.id, operation="text-to-video", credits=credits
            )

        first, same = await asyncio.gather(publish(30), publish(30))
        assert first == same and first.version == 1
        later = await publish(40)
        assert later.version == 2 and later.id != first.id
        async with engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            "SELECT version, valid_from, valid_until FROM billing.price_rules "
                            "WHERE model_id=:model ORDER BY version"
                        ),
                        {"model": model.id},
                    )
                )
                .mappings()
                .all()
            )
            assert (
                len(rows) == 2
                and rows[0]["valid_until"] == rows[1]["valid_from"]
                and rows[1]["valid_until"] is None
            )
    finally:
        await engine.dispose()
