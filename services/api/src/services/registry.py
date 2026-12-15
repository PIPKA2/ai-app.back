import hashlib
import json
from uuid import UUID

from ai_types.dtos.v1.manifest import ProviderManifest
from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease, RegisterInstance
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ..config.constants import (
    REGISTRY_MANIFEST_MAX_BYTES,
    REGISTRY_SCHEMA_MAX_DEPTH,
    REGISTRY_SCHEMA_MAX_NODES,
)
from ..errors.registry import InvalidManifest, RegistryPermissionDenied
from ..types.dataclasses.registry import ServiceIdentity
from ..types.protocols.registry import InstanceRegistry, RegistryCatalog


def manifest_digest(manifest: ProviderManifest) -> str:
    # Order-independent model declarations; deterministic nested object encoding.
    data = manifest.model_dump(mode="json")
    data["models"] = sorted(
        data["models"], key=lambda model: (model["external_model_id"], model["operation"])
    )
    try:
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    except (ValueError, RecursionError):
        raise InvalidManifest() from None
    if len(encoded) > REGISTRY_MANIFEST_MAX_BYTES:
        raise InvalidManifest()
    # Conservative subset: do not allow any reference, schema dialect switch,
    # regex or dynamic evaluation during validation of untrusted input.
    forbidden = {
        "$ref",
        "$dynamicRef",
        "$recursiveRef",
        "$schema",
        "$id",
        "$dynamicAnchor",
        "$anchor",
        "pattern",
        "patternProperties",
        "contentSchema",
    }
    count = 0
    for model in manifest.models:
        for schema in (model.input_schema, model.output_schema):
            stack: list[tuple[object, int]] = [(schema, 0)]
            while stack:
                node, depth = stack.pop()
                count += 1
                if count > REGISTRY_SCHEMA_MAX_NODES or depth > REGISTRY_SCHEMA_MAX_DEPTH:
                    raise InvalidManifest()
                if isinstance(node, dict):
                    if forbidden.intersection(node):
                        raise InvalidManifest()
                    stack.extend((value, depth + 1) for value in node.values())
                elif isinstance(node, list):
                    stack.extend((value, depth + 1) for value in node)
            try:
                Draft202012Validator.check_schema(schema)
            except (SchemaError, RecursionError):
                raise InvalidManifest() from None
    return hashlib.sha256(encoded).hexdigest()


class RegistryService:
    """Internal application service. Only verified service identities may call it."""

    def __init__(self, *, catalog: RegistryCatalog, registry: InstanceRegistry) -> None:
        self._catalog = catalog
        self._registry = registry

    async def register(
        self, *, identity: ServiceIdentity, request: RegisterInstance
    ) -> InstanceLease:
        if identity.provider != request.manifest.provider:
            raise RegistryPermissionDenied()
        digest = manifest_digest(request.manifest)
        await self._catalog.discover(identity=identity, manifest=request.manifest, digest=digest)
        return await self._registry.register(
            InstanceLease(
                instance_id=request.instance_id,
                service_id=identity.id,
                auth_version=identity.auth_version,
                provider=identity.provider,
                adapter_version=request.adapter_version,
                manifest_version=request.manifest.manifest_version,
                manifest_digest=digest,
                ready=request.ready,
            )
        )

    async def heartbeat(
        self, *, identity: ServiceIdentity, request: InstanceHeartbeat
    ) -> InstanceLease:
        if not await self._catalog.authorize(identity):
            raise RegistryPermissionDenied()
        return await self._registry.heartbeat(identity=identity, heartbeat=request)

    async def unregister(self, *, identity: ServiceIdentity, instance_id: UUID) -> None:
        if not await self._catalog.authorize(identity):
            raise RegistryPermissionDenied()
        await self._registry.unregister(identity=identity, instance_id=instance_id)
