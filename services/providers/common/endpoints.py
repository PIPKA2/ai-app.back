import json
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Generic, Literal, TypeVar

from pydantic import Field

from ai_types.enums import HTTPMethod
from ai_types.schemas.base import Contract


EndpointKey = TypeVar("EndpointKey", bound=StrEnum)


class EndpointSpec(Contract):
    """Transport metadata, not a business operation or an arbitrary URL."""

    method: HTTPMethod
    path: str = Field(
        min_length=2,
        max_length=512,
        pattern=r"^/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*$",
    )


class EndpointConfig(Contract):
    schema_version: Literal[1]
    endpoints: dict[str, EndpointSpec] = Field(min_length=1, max_length=128)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate endpoint configuration key")
        result[key] = value
    return result


class EndpointRegistry(Generic[EndpointKey]):
    """Validated immutable route map owned by one provider."""

    def __init__(self, *, endpoints: Mapping[EndpointKey, EndpointSpec]) -> None:
        self._endpoints = MappingProxyType(dict(endpoints))

    @classmethod
    def from_json(cls, raw: str, *, key_type: type[EndpointKey]) -> "EndpointRegistry[EndpointKey]":
        if len(raw.encode("utf-8")) > 65_536:
            raise ValueError("Endpoint configuration exceeds size limit")
        config = EndpointConfig.model_validate(json.loads(raw, object_pairs_hook=_unique_object))
        expected = {key.value for key in key_type}
        if config.endpoints.keys() != expected:
            raise ValueError("Missing or unknown endpoint configuration keys")
        return cls(endpoints={key: config.endpoints[key.value] for key in key_type})

    def __getitem__(self, key: EndpointKey) -> EndpointSpec:
        return self._endpoints[key]
