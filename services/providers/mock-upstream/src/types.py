from typing import Literal

from ai_types.dtos.v1.messages import SubmitPayload
from pydantic import Field, model_validator


class MockSubmit(SubmitPayload):
    operation: Literal["text-to-image", "text-to-video"]
    external_model_id: str = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def validate_inputs(self) -> "MockSubmit":
        prompt = self.payload.get("prompt")
        allowed = {"prompt", "duration"} if self.operation == "text-to-video" else {"prompt"}
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt) > 4000
            or set(self.payload) - allowed
        ):
            raise ValueError("Invalid mock inputs")
        if "duration" in self.payload:
            duration = self.payload["duration"]
            if (
                not isinstance(duration, (int, float))
                or isinstance(duration, bool)
                or not 1 <= duration <= 10
                or int(duration) != duration
            ):
                raise ValueError("Invalid mock duration")
        return self
