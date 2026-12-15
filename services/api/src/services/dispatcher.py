from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from ..config.constants import DISPATCH_BACKOFF_SECONDS, DISPATCH_BATCH_SIZE
from ..errors.dispatcher import DispatchUnavailable
from ..errors.registry import RegistryError
from ..types.dataclasses.dispatcher import DispatchReservation, DispatchRoute
from ..types.dataclasses.registry import ServiceIdentity
from ..types.protocols.dispatcher import DispatchRepositoryProtocol
from ..types.protocols.registry import InstanceRegistry, RegistryCatalog


class Dispatcher:
    def __init__(
        self,
        *,
        repository: DispatchRepositoryProtocol,
        registry: InstanceRegistry,
        catalog: RegistryCatalog,
    ) -> None:
        self._repository = repository
        self._registry = registry
        self._catalog = catalog

    async def _ready(self, route: DispatchRoute) -> bool:
        for lease in await self._registry.ready(
            provider=route.provider, manifest_digest=route.manifest_digest
        ):
            if (
                lease.ready
                and not lease.draining
                and lease.provider == route.provider
                and lease.manifest_version == route.manifest_version
                and lease.manifest_digest == route.manifest_digest
                and await self._catalog.authorize(
                    ServiceIdentity(
                        id=lease.service_id,
                        provider_id=route.provider_id,
                        provider=route.provider,
                        auth_version=lease.auth_version,
                    )
                )
            ):
                return True
        return False

    async def _dispatch(self, generation_id: UUID) -> DispatchReservation | None:
        for route in await self._repository.routes(generation_id=generation_id):
            # No network calls during the reservation transaction. A later claim
            # must revalidate live worker state; a lease snapshot is not ownership.
            if await self._ready(route):
                result = await self._repository.reserve(generation_id=generation_id, route=route)
                if result is not None:
                    return result
        await self._repository.defer(generation_id=generation_id, delay=DISPATCH_BACKOFF_SECONDS)
        return None

    async def run_once(self) -> tuple[DispatchReservation, ...]:
        results = []
        try:
            for generation_id in await self._repository.due(limit=DISPATCH_BATCH_SIZE):
                result = await self._dispatch(generation_id)
                if result is not None:
                    results.append(result)
        except (RegistryError, SQLAlchemyError):
            raise DispatchUnavailable() from None
        return tuple(results)
