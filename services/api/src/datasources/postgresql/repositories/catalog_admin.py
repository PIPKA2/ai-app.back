from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import UUID, uuid4

from ai_types.dtos.v1.manifest import ProviderManifest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.catalog_admin import CatalogConflict, CatalogUnavailable, InvalidCatalogOperation
from ....errors.identity import PermissionDenied, ResourceNotFound
from ....types.dataclasses.authenticated_user import AuthenticatedUser
from ....types.dataclasses.catalog_admin import CatalogEntry, PublishedPrice
from ....types.enums.catalog_admin import CatalogResource
from .. import queries
from .identity import UserRepository


class CatalogAdminRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def _transaction(self, actor: AuthenticatedUser) -> AsyncIterator[AsyncSession]:
        try:
            async with self._sessions.transaction() as session:
                user = await UserRepository(session=session).get(actor.user.id, for_update=True)
                if (
                    user is None
                    or user.role != "admin"
                    or user.status != "active"
                    or user.auth_version != actor.session.auth_version
                ):
                    raise PermissionDenied()
                yield session
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) in ("23505", "23P01"):
                raise CatalogConflict() from None
            raise CatalogUnavailable() from None
        except SQLAlchemyError:
            raise CatalogUnavailable() from None

    @staticmethod
    async def _audit(
        session: AsyncSession,
        *,
        actor: AuthenticatedUser,
        resource: str,
        resource_id: UUID,
        action: str,
    ) -> None:
        await session.execute(
            queries.AUDIT_CATALOG,
            {
                "id": uuid4(),
                "actor": str(actor.user.id),
                "action": action,
                "resource_type": resource,
                "resource_id": str(resource_id),
            },
        )

    async def create(
        self, *, actor: AuthenticatedUser, resource: CatalogResource, slug: str, display_name: str
    ) -> CatalogEntry:
        statement = queries.CATALOG_CREATE_STATEMENTS.get(resource)
        if statement is None:
            raise InvalidCatalogOperation()
        async with self._transaction(actor) as session:
            row = (
                (
                    await session.execute(
                        statement, {"id": uuid4(), "slug": slug, "name": display_name}
                    )
                )
                .mappings()
                .one()
            )
            await self._audit(
                session,
                actor=actor,
                resource=resource.value,
                resource_id=row["id"],
                action="catalog.create",
            )
            return CatalogEntry(**dict(row))

    async def set_enabled(
        self,
        *,
        actor: AuthenticatedUser,
        resource: CatalogResource,
        resource_id: UUID,
        enabled: bool,
    ) -> CatalogEntry:
        statement = queries.CATALOG_ENABLED_STATEMENTS.get(resource)
        if statement is None:
            raise InvalidCatalogOperation()
        async with self._transaction(actor) as session:
            if resource == CatalogResource.PROVIDER and not enabled:
                # Serialize with dispatch reservation and protect existing jobs.
                if (
                    await session.execute(queries.LOCK_CATALOG_PROVIDER, {"id": resource_id})
                ).scalar_one_or_none() is None:
                    raise ResourceNotFound()
                usage = (
                    await session.execute(
                        queries.DISPATCH_PROVIDER_USAGE, {"provider_id": resource_id}
                    )
                ).scalar_one()
                if usage:
                    raise CatalogConflict()
            row = (
                (await session.execute(statement, {"id": resource_id, "enabled": enabled}))
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ResourceNotFound()
            await self._audit(
                session,
                actor=actor,
                resource=resource.value,
                resource_id=resource_id,
                action="catalog.enable" if enabled else "catalog.disable",
            )
            return CatalogEntry(**dict(row))

    @staticmethod
    async def _manifest(
        session: AsyncSession, *, provider_id: UUID, manifest_version: int
    ) -> ProviderManifest:
        raw = (
            await session.execute(
                queries.CATALOG_MANIFEST, {"provider_id": provider_id, "version": manifest_version}
            )
        ).scalar_one_or_none()
        if raw is None:
            raise ResourceNotFound()
        try:
            manifest = ProviderManifest.model_validate(raw)
        except ValidationError:
            raise CatalogUnavailable() from None
        if manifest.manifest_version != manifest_version:
            raise CatalogUnavailable()
        return manifest

    async def read_manifest(
        self, *, actor: AuthenticatedUser, provider_id: UUID, manifest_version: int
    ) -> ProviderManifest:
        async with self._transaction(actor) as session:
            return await self._manifest(
                session, provider_id=provider_id, manifest_version=manifest_version
            )

    async def approve(
        self,
        *,
        actor: AuthenticatedUser,
        provider_id: UUID,
        model_id: UUID,
        manifest_version: int,
        external_model_id: str,
        operation: str,
    ) -> CatalogEntry:
        async with self._transaction(actor) as session:
            for statement, resource_id in (
                (queries.LOCK_CATALOG_PROVIDER, provider_id),
                (queries.LOCK_CATALOG_MODEL, model_id),
            ):
                if (
                    await session.execute(statement, {"id": resource_id})
                ).scalar_one_or_none() is None:
                    raise ResourceNotFound()
            manifest = await self._manifest(
                session, provider_id=provider_id, manifest_version=manifest_version
            )
            capability = next(
                (
                    item
                    for item in manifest.models
                    if item.external_model_id == external_model_id and item.operation == operation
                ),
                None,
            )
            if capability is None:
                raise InvalidCatalogOperation()
            data = capability.model_dump(mode="json")
            row = (
                (
                    await session.execute(
                        queries.INSERT_CATALOG_ROUTE,
                        {
                            "id": uuid4(),
                            "provider_id": provider_id,
                            "model_id": model_id,
                            "external_model_id": external_model_id,
                            "operation": operation,
                            "input_schema": data["input_schema"],
                            "output_schema": data["output_schema"],
                            "capabilities": {
                                key: value
                                for key, value in data.items()
                                if key.startswith("supports_")
                            },
                            "version": manifest_version,
                        },
                    )
                )
                .mappings()
                .one()
            )
            await self._audit(
                session,
                actor=actor,
                resource="route",
                resource_id=row["id"],
                action="catalog.approve",
            )
            return CatalogEntry(**dict(row))

    async def publish_price(
        self, *, actor: AuthenticatedUser, model_id: UUID, operation: str, credits: int
    ) -> PublishedPrice:
        async with self._transaction(actor) as session:
            if (
                await session.execute(queries.LOCK_CATALOG_MODEL, {"id": model_id})
            ).scalar_one_or_none() is None:
                raise ResourceNotFound()
            at = (await session.execute(queries.CATALOG_PRICE_CLOCK)).scalar_one()
            params = {"model_id": model_id, "operation": operation}
            latest = (
                (await session.execute(queries.CATALOG_PRICE_WINDOWS, params)).mappings().first()
            )
            opened = (
                (await session.execute(queries.CATALOG_PRICE_OPEN_WINDOWS, {**params, "at": at}))
                .mappings()
                .all()
            )
            if len(opened) > 1 or (opened and opened[0]["valid_from"] >= at):
                raise CatalogConflict()
            if opened and opened[0]["pricing"] == {"credits": credits}:
                return PublishedPrice(
                    id=opened[0]["id"], version=opened[0]["version"], credits=credits
                )
            if opened:
                await session.execute(
                    queries.CLOSE_CATALOG_PRICE, {"id": opened[0]["id"], "at": at}
                )
            price = PublishedPrice(
                id=uuid4(), version=latest["version"] + 1 if latest else 1, credits=credits
            )
            await session.execute(
                queries.INSERT_CATALOG_PRICE,
                {
                    **params,
                    "id": price.id,
                    "version": price.version,
                    "pricing": {"credits": credits},
                    "at": at,
                },
            )
            await self._audit(
                session,
                actor=actor,
                resource="price_rule",
                resource_id=price.id,
                action="catalog.publish_price",
            )
            return price

    async def set_dispatch_limit(
        self, *, actor: AuthenticatedUser, provider_id: UUID, max_active_tasks: int
    ) -> None:
        async with self._transaction(actor) as session:
            if (
                await session.execute(queries.LOCK_CATALOG_PROVIDER, {"id": provider_id})
            ).scalar_one_or_none() is None:
                raise ResourceNotFound()
            await session.execute(
                queries.UPSERT_PROVIDER_DISPATCH_LIMIT,
                {
                    "provider_id": provider_id,
                    "max_active_tasks": max_active_tasks,
                },
            )
            await self._audit(
                session,
                actor=actor,
                resource="provider",
                resource_id=provider_id,
                action="catalog.set_dispatch_limit",
            )

    async def set_dispatch_cost(
        self, *, actor: AuthenticatedUser, route_id: UUID, estimated_cost: Decimal, cost_unit: str
    ) -> None:
        async with self._transaction(actor) as session:
            if (
                await session.execute(queries.LOCK_CATALOG_ROUTE, {"id": route_id})
            ).scalar_one_or_none() is None:
                raise ResourceNotFound()
            await session.execute(
                queries.UPSERT_ROUTE_DISPATCH_COST,
                {
                    "route_id": route_id,
                    "estimated_cost": estimated_cost,
                    "cost_unit": cost_unit,
                },
            )
            await self._audit(
                session,
                actor=actor,
                resource="route",
                resource_id=route_id,
                action="catalog.set_dispatch_cost",
            )
