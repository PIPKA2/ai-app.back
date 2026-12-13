from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from .manifest import ProviderManifest
from ...schemas.base import Contract


AdapterVersion = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")]


class RegisterInstance(Contract):
    instance_id: UUID
    adapter_version: AdapterVersion
    manifest: ProviderManifest
    ready: bool = False


class InstanceHeartbeat(Contract):
    instance_id: UUID
    ready: bool
    draining: bool = False


class InstanceLease(Contract):
    instance_id: UUID
    service_id: UUID
    auth_version: int = Field(default=1, ge=1, le=2**53 - 1)
    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")
    adapter_version: AdapterVersion
    manifest_version: int = Field(ge=1, le=2**31 - 1)
    manifest_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    ready: bool
    draining: bool = False

    @model_validator(mode="after")
    def validate_draining(self) -> "InstanceLease":
        if self.ready and self.draining:
            raise ValueError("Draining instance cannot be ready")
        return self
