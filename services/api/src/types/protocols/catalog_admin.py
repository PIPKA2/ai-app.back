from decimal import Decimal
from typing import Protocol
from uuid import UUID

from ai_types.dtos.v1.manifest import ProviderManifest

from ..dataclasses.authenticated_user import AuthenticatedUser
from ..dataclasses.catalog_admin import CatalogEntry, PublishedPrice
from ..enums.catalog_admin import CatalogResource


class CatalogAdminRepositoryProtocol(Protocol):
    async def create(
        self, *, actor: AuthenticatedUser, resource: CatalogResource, slug: str, display_name: str
    ) -> CatalogEntry: ...
    async def set_enabled(
        self,
        *,
        actor: AuthenticatedUser,
        resource: CatalogResource,
        resource_id: UUID,
        enabled: bool,
    ) -> CatalogEntry: ...
    async def read_manifest(
        self, *, actor: AuthenticatedUser, provider_id: UUID, manifest_version: int
    ) -> ProviderManifest: ...
    async def approve(
        self,
        *,
        actor: AuthenticatedUser,
        provider_id: UUID,
        model_id: UUID,
        manifest_version: int,
        external_model_id: str,
        operation: str,
    ) -> CatalogEntry: ...
    async def publish_price(
        self, *, actor: AuthenticatedUser, model_id: UUID, operation: str, credits: int
    ) -> PublishedPrice: ...

    async def set_dispatch_limit(
        self, *, actor: AuthenticatedUser, provider_id: UUID, max_active_tasks: int
    ) -> None: ...
    async def set_dispatch_cost(
        self, *, actor: AuthenticatedUser, route_id: UUID, estimated_cost: Decimal, cost_unit: str
    ) -> None: ...
