from uuid import UUID

from pydantic import Field

from ai_types.enums.claims import ClaimDisposition
from ai_types.schemas.base import Contract

from .messages import SubmitCommand


class ClaimRequest(Contract):
    instance_id: UUID
    command: SubmitCommand


class ClaimResponse(Contract):
    disposition: ClaimDisposition


class SubmitIntentRequest(Contract):
    generation_id: UUID
    attempt_id: UUID
    instance_id: UUID
    fence: int = Field(strict=True, ge=1, le=2**63 - 1)


class SubmitIntentResponse(Contract):
    external_idempotency_key: str = Field(min_length=1, max_length=256)
