from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, SecretStr



class CredentialContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    account_id: UUID
    credential_version: int
    api_key: SecretStr | None = None
    access_token: SecretStr | None = None


class SubmitResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    external_task_id: str
    state: Literal["processing", "succeeded", "failed"]


class PollResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["processing", "succeeded", "failed", "cancelled", "unknown"]
    result_refs: tuple[str, ...] = ()
