from uuid import UUID

from pydantic import Field

from ai_types.schemas.base import Contract

from .polling import PollClaim


class MediaStageResponse(Contract):
    recorded: bool


class MediaClaimRequest(Contract):
    instance_id: UUID


class MediaClaim(PollClaim):
    result_count: int = Field(strict=True, ge=1, le=16)


class MediaClaimResponse(Contract):
    claim: MediaClaim | None
