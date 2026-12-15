import re
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from ..services.credentials import LocalKeyRingProvider
from ..types.protocols.credentials import KeyEncryptionProvider


class DevelopmentKeyOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    enabled: bool = False
    active_key_id: str
    keys: dict[str, SecretStr] = Field(repr=False, min_length=1, max_length=16)

    @model_validator(mode="after")
    def validate_keys(self) -> Self:
        if not self.enabled or self.active_key_id not in self.keys:
            raise ValueError("Development keys require explicit enablement and active key")
        values = []
        for key_id, secret in self.keys.items():
            value = secret.get_secret_value()
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key_id):
                raise ValueError("Invalid development key identifier")
            if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
                raise ValueError("Development key must contain 32 hex-encoded bytes")
            values.append(bytes.fromhex(value))
        if len(set(values)) != len(values):
            raise ValueError("Development keys must be distinct")
        return self

    def build(self) -> KeyEncryptionProvider:
        return LocalKeyRingProvider(
            active_key_id=self.active_key_id,
            keys={
                key_id: bytes.fromhex(secret.get_secret_value())
                for key_id, secret in self.keys.items()
            },
        )
