from uuid import UUID

from pydantic import Field, SecretStr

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


class SubmitCredentialRequest(Contract):
    attempt_id: UUID
    instance_id: UUID
    fence: int = Field(strict=True, ge=1, le=2**63 - 1)


class SubmitCredentialResponse(Contract):
    account_id: UUID
    credential_version: int = Field(ge=1)
    api_key: SecretStr = Field(repr=False)


class SubmitReceiptRequest(SubmitIntentRequest):
    external_task_id: str = Field(min_length=1, max_length=256, repr=False)


class SubmitReceiptResponse(Contract):
    recorded: bool
