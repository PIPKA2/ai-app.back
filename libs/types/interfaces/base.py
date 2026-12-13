from pydantic import (
    BaseModel,
    ConfigDict,
)


class BModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )
