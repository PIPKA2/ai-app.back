from ai_types.dtos.v1.manifest import ProviderManifest
from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.registry import RegistryConflict, RegistryPermissionDenied, RegistryUnavailable
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries


class RegistryCatalogRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def authorize(self, identity: ServiceIdentity) -> bool:
        try:
            async with self._sessions.session() as session:
                result = await session.execute(
                    queries.AUTHORIZE_REGISTRY_SERVICE,
                    {
                        "service": identity.id,
                        "provider_id": identity.provider_id,
                        "slug": identity.provider,
                        "auth_version": identity.auth_version,
                    },
                )
                return result.scalar_one_or_none() is not None
        except SQLAlchemyError:
            raise RegistryUnavailable() from None

    async def discover(
        self, *, identity: ServiceIdentity, manifest: ProviderManifest, digest: str
    ) -> None:
        # Serialize discovery for a provider. Never update approved routes, prices,
        # or provider enabled flags. The manifest version is immutable.
        try:
            async with self._sessions.transaction() as session:
                result = await session.execute(
                    queries.LOCK_REGISTRY_PROVIDER,
                    {
                        "provider_id": identity.provider_id,
                        "slug": identity.provider,
                        "service": identity.id,
                        "auth_version": identity.auth_version,
                    },
                )
                if result.scalar_one_or_none() is None:
                    raise RegistryPermissionDenied()
                existing = await session.execute(
                    queries.LATEST_PROVIDER_MANIFEST, {"provider_id": identity.provider_id}
                )
                row = existing.one_or_none()
                if row is not None:
                    if manifest.manifest_version < row.manifest_version:
                        raise RegistryConflict()
                    if manifest.manifest_version == row.manifest_version:
                        if digest != row.manifest_digest:
                            raise RegistryConflict()
                        return
                await session.execute(
                    queries.INSERT_PROVIDER_MANIFEST,
                    {
                        "provider_id": identity.provider_id,
                        "version": manifest.manifest_version,
                        "digest": digest,
                        "manifest": manifest.model_dump_json(),
                        "service": identity.id,
                    },
                )
        except SQLAlchemyError:
            raise RegistryUnavailable() from None
