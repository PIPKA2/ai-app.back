from typing import Literal
from uuid import UUID

from ai_types.dtos.v1.media import MediaClaim
from ai_types.schemas.base import Contract
from pydantic import Field, SecretStr, model_validator

from ..constants import MEDIA_MAX_BYTES


class CredentialContext(Contract):
    account_id: UUID
    credential_version: int = Field(ge=1)
    api_key: SecretStr | None = None
    access_token: SecretStr | None = None


class SubmitResult(Contract):
    external_task_id: str = Field(min_length=1, max_length=256)
    state: Literal["processing", "succeeded", "failed"]


class PollResult(Contract):
    state: Literal["processing", "succeeded", "failed", "cancelled", "unknown"]
    result_refs: tuple[str, ...] = Field(default=(), max_length=16, repr=False)
    error_code: str | None = Field(default=None, max_length=64, repr=False)

    @model_validator(mode="after")
    def validate_results(self) -> "PollResult":
        if self.state == "succeeded" and not self.result_refs:
            raise ValueError("Successful task requires a result")
        if self.state != "succeeded" and self.result_refs:
            raise ValueError("Non-successful task cannot have results")
        return self


class AccountResult(Contract):
    available: bool
    balance: int = Field(ge=0)
    unit: str = Field(min_length=1, max_length=32)


class DownloadedMedia(Contract):
    content_type: Literal["image/png", "video/mp4"]

    data: bytes = Field(min_length=1, max_length=MEDIA_MAX_BYTES, repr=False)


class MediaBatch(Contract):
    claim: MediaClaim

    outputs: tuple[DownloadedMedia, ...] = Field(min_length=1, max_length=16, repr=False)

    @model_validator(mode="after")
    def validate_outputs(self) -> "MediaBatch":
        if (
            len(self.outputs) != self.claim.result_count
            or sum(len(item.data) for item in self.outputs) > MEDIA_MAX_BYTES
        ):
            raise ValueError("Invalid media batch")
        return self
