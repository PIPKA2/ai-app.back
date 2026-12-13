from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SubmitPayload(Contract):
    operation: str = Field(min_length=1, max_length=64)
    external_model_id: str = Field(min_length=1, max_length=256)
    input_ref: str = Field(min_length=1, max_length=256)


class SubmitCommand(Contract):
    schema_version: Literal[1]
    message_id: UUID
    type: Literal["attempt.submit"]
    occurred_at: AwareDatetime
    correlation_id: UUID
    generation_id: UUID
    attempt_id: UUID
    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")
    account_id: UUID
    fence: int = Field(ge=1)
    payload: SubmitPayload
