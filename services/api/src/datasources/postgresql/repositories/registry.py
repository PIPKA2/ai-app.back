from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ai_types.dtos.v1.manifest import ProviderManifest
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.registry import RegistryConflict, RegistryPermissionDenied, RegistryUnavailable
from ....types.dataclasses.registry import ServiceIdentity


class RegistryCatalogRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def authorize(self, identity: ServiceIdentity) -> bool:
        try:
            async with self._sessions.session() as session:
                result = await session.execute(text("""
                    SELECT 1 FROM security.service_identities s
                    JOIN providers.providers p ON p.id = s.provider_id
                    WHERE s.id = :service AND s.provider_id = :provider_id
                      AND p.slug = :slug AND s.enabled AND s.auth_version = :auth_version
                """), {"service": identity.id, "provider_id": identity.provider_id, "slug": identity.provider, "auth_version": identity.auth_version})
                return result.scalar_one_or_none() is not None
        except SQLAlchemyError:
            raise RegistryUnavailable() from None

    async def discover(self, *, identity: ServiceIdentity, manifest: ProviderManifest, digest: str) -> None:
        # Serialize discovery for a provider. Never update approved routes, prices,
        # or provider enabled flags. The manifest version is immutable.
        try:
            async with self._sessions.transaction() as session:
                result = await session.execute(text("""
                    SELECT p.id FROM providers.providers p
                    JOIN security.service_identities s ON s.provider_id = p.id
                    WHERE p.id = :provider_id AND p.slug = :slug
                      AND s.id = :service AND s.enabled AND s.auth_version = :auth_version
                    FOR UPDATE OF p, s
                """), {"provider_id": identity.provider_id, "slug": identity.provider, "service": identity.id, "auth_version": identity.auth_version})
                if result.scalar_one_or_none() is None:
                    raise RegistryPermissionDenied()
                existing = await session.execute(text("""
                    SELECT manifest_version, manifest_digest FROM catalog.provider_manifests
                    WHERE provider_id = :provider_id ORDER BY manifest_version DESC LIMIT 1
                """), {"provider_id": identity.provider_id})
                row = existing.one_or_none()
                if row is not None:
                    if manifest.manifest_version < row.manifest_version:
                        raise RegistryConflict()
                    if manifest.manifest_version == row.manifest_version:
                        if digest != row.manifest_digest:
                            raise RegistryConflict()
                        return
                await session.execute(text("""
                    INSERT INTO catalog.provider_manifests
                        (provider_id, manifest_version, manifest_digest, manifest, discovered_by)
                    VALUES (:provider_id, :version, :digest, CAST(:manifest AS jsonb), :service)
                """), {"provider_id": identity.provider_id, "version": manifest.manifest_version,
                        "digest": digest, "manifest": manifest.model_dump_json(), "service": identity.id})
        except SQLAlchemyError:
            raise RegistryUnavailable() from None
