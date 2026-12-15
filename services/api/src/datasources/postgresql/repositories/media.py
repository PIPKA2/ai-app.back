from ai_types.dtos.v1.media import MediaClaim
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import MEDIA_LEASE_SECONDS
from ....errors.attempt_claims import AttemptClaimUnavailable
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries


class PostgreSQLMediaClaims:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def claim(self, *, identity: ServiceIdentity, lease: InstanceLease) -> MediaClaim | None:
        params = {
            "provider_id": identity.provider_id,
            "provider": identity.provider,
            "service_id": identity.id,
            "auth_version": identity.auth_version,
            "instance_id": str(lease.instance_id),
            "manifest_version": lease.manifest_version,
            "manifest_digest": lease.manifest_digest,
            "lease_seconds": MEDIA_LEASE_SECONDS,
        }
        try:
            async with self._sessions.transaction() as session:
                generation = (
                    await session.execute(queries.MEDIA_LOCK_GENERATION, params)
                ).scalar_one_or_none()
                if generation is None:
                    return None
                params["generation_id"] = generation
                attempt = (
                    await session.execute(queries.MEDIA_LOCK_ATTEMPT, params)
                ).scalar_one_or_none()
                if attempt is None:
                    return None
                params["attempt_id"] = attempt
                row = (
                    (await session.execute(queries.MEDIA_BIND_ATTEMPT, params))
                    .mappings()
                    .one_or_none()
                )
                return MediaClaim(instance_id=lease.instance_id, **row) if row is not None else None
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None
