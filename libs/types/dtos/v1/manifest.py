from typing import Literal

from pydantic import Field, JsonValue, model_validator

from ai_types._types.operation import OperationName
from ai_types.schemas.base import Contract


class ModelCapability(Contract):
    external_model_id: str = Field(min_length=1, max_length=256)
    operation: OperationName
    input_schema: dict[str, JsonValue]
    output_schema: dict[str, JsonValue]
    supports_cancel: bool = False
    supports_idempotency: bool = False
    supports_webhook: bool = False
    supports_lookup: bool = False


class ProviderManifest(Contract):
    """Static capability declaration; readiness and approval are separate."""

    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")
    protocol_version: Literal[1]
    manifest_version: int = Field(ge=1, le=2**31 - 1)
    models: tuple[ModelCapability, ...] = Field(max_length=256)

    @model_validator(mode="after")
    def unique_models(self) -> "ProviderManifest":
        keys = {(model.external_model_id, model.operation) for model in self.models}
        if len(keys) != len(self.models):
            raise ValueError("Duplicate model capability")
        return self
