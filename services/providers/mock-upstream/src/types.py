from typing import Literal

from pydantic import Field

from ai_types.schemas.base import Contract


class MockSubmit(Contract):
    operation: Literal["text-to-image", "text-to-video"]
    external_model_id: str = Field(min_length=1, max_length=256)
    input_ref: str = Field(min_length=1, max_length=256)
