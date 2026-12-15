from datetime import datetime
from typing import Annotated
from uuid import UUID

from ai_types.interfaces.base import BModel
from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr, StringConstraints

from ...config.constants import (
    GENERATION_MAX_PARAMETERS,
    GENERATION_MAX_PROMPT_LENGTH,
    MAX_CREDIT_BALANCE,
)
from ...errors.generation import InvalidGeneration
from ...types.dataclasses.generation import GenerationRecord, GenerationRequest
from ...types.enums.generation import GenerationStatus

Slug = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9_-]*$")
]
Scalar = StrictStr | StrictInt | StrictFloat | StrictBool | None


class QuoteRequest(BModel):
    model: Slug
    operation: Slug
    provider: Slug | None = None
    prompt: Annotated[str, StringConstraints(min_length=1, max_length=GENERATION_MAX_PROMPT_LENGTH)]
    parameters: dict[Annotated[str, StringConstraints(min_length=1, max_length=64)], Scalar] = (
        Field(default_factory=dict, max_length=GENERATION_MAX_PARAMETERS)
    )

    def to_request(self) -> GenerationRequest:
        if "prompt" in self.parameters:
            raise InvalidGeneration()
        return GenerationRequest(
            model=self.model,
            operation=self.operation,
            provider=self.provider,
            payload={"prompt": self.prompt, **self.parameters},
        )


class CreateGenerationRequest(QuoteRequest):
    price_rule_id: UUID
    credits: Annotated[int, Field(strict=True, ge=0, le=MAX_CREDIT_BALANCE)]


class ProviderResponse(BModel):
    slug: str
    display_name: str


class ModelRouteResponse(BModel):
    model: str
    display_name: str
    operation: str
    provider: str
    input_schema: dict[str, object]
    price_rule_id: UUID
    credits: int


class QuoteResponse(BModel):
    price_rule_id: UUID
    price_version: int
    credits: int
    valid_until: datetime | None
    providers: tuple[str, ...]


class GenerationResponse(BModel):
    id: UUID
    model_id: UUID
    operation: str
    status: GenerationStatus
    quoted_price: int
    created_at: datetime
    deadline_at: datetime
    state_version: int

    @classmethod
    def from_record(cls, record: GenerationRecord) -> "GenerationResponse":
        return cls(
            id=record.id,
            model_id=record.model_id,
            operation=record.operation,
            status=record.status,
            quoted_price=record.quoted_price,
            created_at=record.created_at,
            deadline_at=record.deadline_at,
            state_version=record.state_version,
        )


class CursorResponse(BModel):
    created_at: datetime
    id: UUID


class GenerationPageResponse(BModel):
    items: list[GenerationResponse]
    next_cursor: CursorResponse | None
