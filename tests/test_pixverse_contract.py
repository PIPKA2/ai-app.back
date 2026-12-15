import json

import pytest
from ai_provider_sdk.endpoints import EndpointRegistry, EndpointSpec
from ai_types.dtos.v1.manifest import ProviderManifest
from ai_types.enums import HTTPMethod
from pixverse_worker import PixverseEndpoint, PixverseTaskStatus, load_endpoints
from pixverse_worker.manifest import load_manifest
from pydantic import ValidationError


def test_private_endpoints_match_operator_contract() -> None:
    endpoints = load_endpoints()
    assert {endpoint.name: endpoints[endpoint].path for endpoint in PixverseEndpoint} == {
        "AUTH": "/creative_platform/login",
        "TEXT": "/creative_platform/video/t2v",
        "IMAGE": "/creative_platform/video/i2v",
        "UPLOAD_IMAGE": "/creative_platform/media/batch_upload_media",
        "UPLOAD_VIDEO": "/creative_platform/media/upload",
        "LAST_FRAME": "/creative_platform/video/frame/last",
        "UPLOAD_TOKEN": "/creative_platform/getUploadToken",
        "STATUS": "/creative_platform/video/list/personal",
        "TOKEN": "/creative_platform/user/credits",
        "RESTYLE": "/creative_platform/video/restyle",
        "RESTYLE_TEMPLATE": "/creative_platform/restyle/list",
        "TEMPLATES": "/creative_platform/effect/channel/list",
        "EXTEND": "/creative_platform/video/extend",
        "TRANSITION": "/creative_platform/video/frames",
    }


def test_private_status_codes_are_not_public_v2_codes() -> None:
    assert {status.value for status in PixverseTaskStatus} == {1, 10}


def test_endpoint_methods_from_old_client() -> None:
    endpoints = load_endpoints()
    for key in PixverseEndpoint:
        assert endpoints[key].method == (
            HTTPMethod.GET if key is PixverseEndpoint.TOKEN else HTTPMethod.POST
        )


@pytest.mark.parametrize(
    "path", ["https://example.test/a", "//example.test/a", "/../a", "/a?token=x", "/a#b", "/a/%2f"]
)
def test_endpoint_rejects_non_relative_or_unsafe_paths(path: str) -> None:
    with pytest.raises(ValidationError):
        EndpointSpec(method=HTTPMethod.POST, path=path)


def test_endpoint_registry_rejects_missing_and_duplicate_keys() -> None:
    with pytest.raises(ValueError, match="Missing or unknown"):
        EndpointRegistry.from_json(
            json.dumps(
                {
                    "schema_version": 1,
                    "endpoints": {
                        "text": {"method": "POST", "path": "/text"},
                    },
                }
            ),
            key_type=PixverseEndpoint,
        )
    with pytest.raises(ValueError, match="Duplicate"):
        EndpointRegistry.from_json(
            '{"schema_version":1,"schema_version":1,"endpoints":{}}', key_type=PixverseEndpoint
        )


def test_draft_manifest_advertises_no_unverified_models() -> None:
    manifest = load_manifest()
    assert manifest.provider == "pixverse"
    assert manifest.models == ()
    assert ProviderManifest.model_validate_json(manifest.model_dump_json()) == manifest
    assert "creative_platform" not in manifest.model_dump_json()
