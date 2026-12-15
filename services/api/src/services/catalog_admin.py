import re
from decimal import Decimal
from uuid import UUID

from ai_types.dtos.v1.manifest import ProviderManifest

from ..config.constants import GENERATION_TEXT_OPERATIONS, MAX_CREDIT_BALANCE
from ..errors.catalog_admin import InvalidCatalogOperation
from ..errors.identity import PermissionDenied
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.catalog_admin import CatalogEntry, PublishedPrice
from ..types.enums.catalog_admin import CatalogResource
from ..types.protocols.catalog_admin import CatalogAdminRepositoryProtocol


class CatalogAdminService:
    def __init__(self, *, catalog: CatalogAdminRepositoryProtocol) -> None:
        self._catalog = catalog

    @staticmethod
    def _require_admin(actor: AuthenticatedUser) -> None:
        if actor.user.role != "admin" or actor.user.status != "active":
            raise PermissionDenied()

    async def create(
        self, *, actor: AuthenticatedUser, resource: CatalogResource, slug: str, display_name: str
    ) -> CatalogEntry:
        self._require_admin(actor)
        if (
            resource not in (CatalogResource.PROVIDER, CatalogResource.MODEL)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", slug)
            or not 1 <= len(display_name.strip()) <= 128
            or "\x00" in display_name
        ):
            raise InvalidCatalogOperation()
        return await self._catalog.create(
            actor=actor, resource=resource, slug=slug, display_name=display_name.strip()
        )

    async def set_enabled(
        self,
        *,
        actor: AuthenticatedUser,
        resource: CatalogResource,
        resource_id: UUID,
        enabled: bool,
    ) -> CatalogEntry:
        self._require_admin(actor)
        return await self._catalog.set_enabled(
            actor=actor, resource=resource, resource_id=resource_id, enabled=enabled
        )

    async def read_manifest(
        self, *, actor: AuthenticatedUser, provider_id: UUID, manifest_version: int
    ) -> ProviderManifest:
        self._require_admin(actor)
        if not 1 <= manifest_version <= 2**31 - 1:
            raise InvalidCatalogOperation()
        return await self._catalog.read_manifest(
            actor=actor, provider_id=provider_id, manifest_version=manifest_version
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
        self._require_admin(actor)
        if (
            operation not in GENERATION_TEXT_OPERATIONS
            or not 1 <= manifest_version <= 2**31 - 1
            or not 1 <= len(external_model_id) <= 256
        ):
            raise InvalidCatalogOperation()
        return await self._catalog.approve(
            actor=actor,
            provider_id=provider_id,
            model_id=model_id,
            manifest_version=manifest_version,
            external_model_id=external_model_id,
            operation=operation,
        )

    async def publish_price(
        self, *, actor: AuthenticatedUser, model_id: UUID, operation: str, credits: int
    ) -> PublishedPrice:
        self._require_admin(actor)
        if (
            operation not in GENERATION_TEXT_OPERATIONS
            or type(credits) is not int
            or not 0 <= credits <= MAX_CREDIT_BALANCE
        ):
            raise InvalidCatalogOperation()
        return await self._catalog.publish_price(
            actor=actor, model_id=model_id, operation=operation, credits=credits
        )

    async def set_dispatch_limit(
        self, *, actor: AuthenticatedUser, provider_id: UUID, max_active_tasks: int
    ) -> None:
        self._require_admin(actor)
        if type(max_active_tasks) is not int or not 1 <= max_active_tasks <= 10000:
            raise InvalidCatalogOperation()
        await self._catalog.set_dispatch_limit(
            actor=actor, provider_id=provider_id, max_active_tasks=max_active_tasks
        )

    async def set_dispatch_cost(
        self, *, actor: AuthenticatedUser, route_id: UUID, estimated_cost: Decimal, cost_unit: str
    ) -> None:
        self._require_admin(actor)
        if (
            not isinstance(estimated_cost, Decimal)
            or not estimated_cost.is_finite()
            or not 0 <= estimated_cost < Decimal("10000000000000000")
            or not isinstance(exponent := estimated_cost.as_tuple().exponent, int)
            or exponent < -8
            or not re.fullmatch(r"[A-Z0-9_]{1,32}", cost_unit)
        ):
            raise InvalidCatalogOperation()
        await self._catalog.set_dispatch_cost(
            actor=actor, route_id=route_id, estimated_cost=estimated_cost, cost_unit=cost_unit
        )
