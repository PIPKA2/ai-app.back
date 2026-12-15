from ai_storage.types.dataclasses.media import MediaPayload
from ai_types.dtos.v1.attempts import SubmitIntentRequest

from ..config.constants import MEDIA_OPERATION_CONTENT_TYPES
from ..errors.attempt_claims import MediaClaimDenied
from ..types.dataclasses.media import MediaTarget
from ..types.dataclasses.registry import ServiceIdentity
from ..types.protocols.credential_broker import LiveLeaseLookup
from ..types.protocols.media import MediaBatchStore, MediaStagingRepository
from .media import require_media_lease


class MediaStagingService:
    """Trusted core boundary; no wallet settlement here."""

    def __init__(
        self, *, repository: MediaStagingRepository, leases: LiveLeaseLookup, store: MediaBatchStore
    ) -> None:
        self._repository = repository
        self._leases = leases
        self._store = store

    async def authorize(
        self, *, identity: ServiceIdentity, request: SubmitIntentRequest
    ) -> MediaTarget:
        lease = await require_media_lease(
            leases=self._leases, identity=identity, instance_id=request.instance_id
        )
        return await self._repository.authorize(identity=identity, lease=lease, request=request)

    async def stage(
        self,
        *,
        identity: ServiceIdentity,
        request: SubmitIntentRequest,
        outputs: tuple[MediaPayload, ...],
    ) -> bool:
        lease = await require_media_lease(
            leases=self._leases, identity=identity, instance_id=request.instance_id
        )
        target = await self._repository.authorize(identity=identity, lease=lease, request=request)
        content_type = MEDIA_OPERATION_CONTENT_TYPES.get(target.operation)
        if content_type is None:
            raise MediaClaimDenied()
        stored = await self._store.stage_batch(
            user_id=target.user_id,
            generation_id=request.generation_id,
            attempt_id=request.attempt_id,
            outputs=outputs,
            expected_count=target.result_count,
            expected_content_type=content_type,
        )
        if (
            await require_media_lease(
                leases=self._leases, identity=identity, instance_id=request.instance_id
            )
            != lease
        ):
            raise MediaClaimDenied()
        return await self._repository.record(
            identity=identity, lease=lease, request=request, target=target, stored=stored
        )
