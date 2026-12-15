from ai_storage.types.dataclasses.media import StoredMedia
from ai_types.dtos.v1.attempts import SubmitIntentRequest
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.attempt_claims import AttemptClaimUnavailable, MediaClaimDenied
from ....types.dataclasses.media import MediaTarget
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries


class PostgreSQLMediaStaging:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    @staticmethod
    def _binding(
        *, identity: ServiceIdentity, lease: InstanceLease, request: SubmitIntentRequest
    ) -> dict[str, object]:
        return {
            "provider_id": identity.provider_id,
            "provider": identity.provider,
            "service_id": identity.id,
            "auth_version": identity.auth_version,
            "instance_id": str(request.instance_id),
            "manifest_version": lease.manifest_version,
            "manifest_digest": lease.manifest_digest,
            "generation_id": request.generation_id,
            "attempt_id": request.attempt_id,
            "fence": request.fence,
        }

    @staticmethod
    async def _lock(session: AsyncSession, params: dict[str, object]) -> MediaTarget:
        if (
            await session.execute(queries.MEDIA_STAGE_LOCK_GENERATION, params)
        ).scalar_one_or_none() is None:
            raise MediaClaimDenied()
        row = (await session.execute(queries.MEDIA_STAGE_BINDING, params)).mappings().one_or_none()
        if row is None or row["result_count"] is None:
            raise MediaClaimDenied()
        return MediaTarget(**row)

    async def authorize(
        self, *, identity: ServiceIdentity, lease: InstanceLease, request: SubmitIntentRequest
    ) -> MediaTarget:
        try:
            async with self._sessions.transaction() as session:
                return await self._lock(
                    session, self._binding(identity=identity, lease=lease, request=request)
                )
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None

    async def record(
        self,
        *,
        identity: ServiceIdentity,
        lease: InstanceLease,
        request: SubmitIntentRequest,
        target: MediaTarget,
        stored: tuple[StoredMedia, ...],
    ) -> bool:
        params = self._binding(identity=identity, lease=lease, request=request)
        try:
            async with self._sessions.transaction() as session:
                if (
                    await self._lock(session, params) != target
                    or len(stored) != target.result_count
                ):
                    raise MediaClaimDenied()
                rows = [
                    {
                        "output_index": index,
                        "object_key": item.key,
                        "content_type": item.content_type,
                        "byte_size": item.size,
                        "sha256": bytes.fromhex(item.sha256),
                    }
                    for index, item in enumerate(stored)
                ]
                previous = (
                    (await session.execute(queries.MEDIA_STAGE_RECEIPTS, params)).mappings().all()
                )
                if previous:
                    if [dict(row) for row in previous] != rows:
                        raise MediaClaimDenied()
                    return False
                for row in rows:
                    await session.execute(
                        queries.MEDIA_STAGE_INSERT, {**params, **row, "user_id": target.user_id}
                    )
                return True
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None
