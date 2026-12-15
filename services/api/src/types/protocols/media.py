from typing import Protocol
from uuid import UUID

from ai_storage.types.dataclasses.media import MediaPayload, StoredMedia
from ai_types.dtos.v1.attempts import SubmitIntentRequest
from ai_types.dtos.v1.media import MediaClaim
from ai_types.dtos.v1.registry import InstanceLease

from ..dataclasses.media import MediaTarget
from ..dataclasses.registry import ServiceIdentity


class MediaClaimRepository(Protocol):
    async def claim(
        self, *, identity: ServiceIdentity, lease: InstanceLease
    ) -> MediaClaim | None: ...


class MediaStagingRepository(Protocol):
    async def authorize(
        self, *, identity: ServiceIdentity, lease: InstanceLease, request: SubmitIntentRequest
    ) -> MediaTarget: ...

    async def record(
        self,
        *,
        identity: ServiceIdentity,
        lease: InstanceLease,
        request: SubmitIntentRequest,
        target: MediaTarget,
        stored: tuple[StoredMedia, ...],
    ) -> bool: ...


class MediaBatchStore(Protocol):
    async def stage_batch(
        self,
        *,
        user_id: UUID,
        generation_id: UUID,
        attempt_id: UUID,
        outputs: tuple[MediaPayload, ...],
        expected_count: int,
        expected_content_type: str,
    ) -> tuple[StoredMedia, ...]: ...
