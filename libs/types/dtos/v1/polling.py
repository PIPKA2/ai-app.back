from uuid import UUID

from pydantic import Field, model_validator

from ai_types.enums.polling import PollState
from ai_types.schemas.base import Contract

from .attempts import SubmitIntentRequest


class PollClaimRequest(Contract):
    instance_id: UUID


class PollClaim(SubmitIntentRequest):
    account_id: UUID

    external_task_id: str = Field(min_length=1, max_length=256, repr=False)


class PollClaimResponse(Contract):
    claim: PollClaim | None


class PollReceiptRequest(SubmitIntentRequest):
    state: PollState

    result_count: int = Field(strict=True, ge=0, le=16)

    @model_validator(mode='after')
    def validate_count(self) -> 'PollReceiptRequest':
        if (self.state == PollState.SUCCEEDED) != (self.result_count > 0):
            raise ValueError('Invalid result count')
        return self


class PollReceiptResponse(Contract):
    recorded: bool
