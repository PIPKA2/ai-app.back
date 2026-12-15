from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from ai_http.base import BaseHTTPClient
from ai_provider_sdk.client import BaseProviderClient
from ai_provider_sdk.errors import (
    ProviderOutcomeUnknown,
    ProviderRateLimited,
    ProviderRejected,
    ProviderUnauthorized,
)
from ai_provider_sdk.types.dtos import CredentialContext, PollResult
from ai_types.dtos.v1.messages import SubmitPayload
from mock_upstream.adapter import MockAdapter
from mock_upstream.app import create_app
from pydantic import SecretStr, ValidationError


def credentials() -> CredentialContext:
    return CredentialContext(
        account_id=uuid4(), credential_version=1, api_key=SecretStr("fixture-only")
    )


def payload(operation: str = "text-to-image", ref: str = "Test prompt") -> SubmitPayload:
    return SubmitPayload(
        operation=operation, external_model_id=f"mock-{operation}", payload={"prompt": ref}
    )


def adapter(client: httpx.AsyncClient) -> MockAdapter:
    return MockAdapter(client=BaseProviderClient(http=BaseHTTPClient(client=client)))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation,mime,signature",
    [("text-to-image", "image/png", b"\x89PNG"), ("text-to-video", "video/mp4", b"ftyp")],
)
async def test_submit_poll_result_persisted(
    tmp_path: Path, operation: str, mime: str, signature: bytes
) -> None:
    db = tmp_path / "jobs.sqlite3"
    cred = credentials()
    app = create_app(store_path=db, test_key="fixture-only")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://mock.test"
    ) as client:
        sdk = adapter(client)
        assert len(sdk.manifest().models) == 2
        first = await sdk.submit(payload(operation), cred, "idempotency-1")
        assert first == await sdk.submit(payload(operation), cred, "idempotency-1")
        with pytest.raises(ProviderRejected):
            await sdk.submit(payload(operation, "changed"), cred, "idempotency-1")
        assert (await sdk.poll(first.external_task_id, cred)).state == "processing"
    # Re-open the upstream and adapter with the same store (not shared process memory).
    app = create_app(store_path=db, test_key="fixture-only")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://mock.test"
    ) as client:
        sdk = adapter(client)
        assert (await sdk.poll(first.external_task_id, cred)).state == "processing"
        result = await sdk.poll(first.external_task_id, cred)
        assert result.state == "succeeded"
        assert (await sdk.cancel(first.external_task_id, cred)) == result
        assert (await sdk.check_account(cred)).available
        media = await client.get(
            result.result_refs[0],
            headers={"X-Mock-Account": str(cred.account_id), "X-Mock-Key": "fixture-only"},
        )
        assert media.headers["content-type"] == mime and signature in media.content[:32]
        with pytest.raises(ProviderRejected):
            await sdk.poll(first.external_task_id, credentials())
        assert (
            await client.get(
                result.result_refs[0],
                headers={"X-Mock-Account": str(uuid4()), "X-Mock-Key": "fixture-only"},
            )
        ).status_code == 404


class LoseResponse(httpx.AsyncBaseTransport):
    def __init__(self, upstream: httpx.AsyncBaseTransport) -> None:
        self.upstream = upstream
        self.lost = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self.upstream.handle_async_request(request)
        if request.method == "POST" and not self.lost:
            self.lost = True
            await response.aclose()
            raise httpx.ReadTimeout("fixture error", request=request)
        return response

    async def aclose(self) -> None:
        await self.upstream.aclose()


@pytest.mark.asyncio
async def test_accepted_but_response_lost(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    db = tmp_path / "jobs.sqlite3"
    app = create_app(store_path=db, test_key="fixture-only")
    cred = credentials()
    transport = LoseResponse(httpx.ASGITransport(app=app))
    async with httpx.AsyncClient(transport=transport, base_url="http://mock.test") as client:
        sdk = adapter(client)
        with pytest.raises(ProviderOutcomeUnknown):
            await sdk.submit(payload(), cred, "recover")
        with closing(sqlite3.connect(db)) as conn:
            accepted_id = conn.execute("SELECT id FROM jobs").fetchone()[0]
        # This mock explicitly advertises idempotent submit.
        # Generic workers must not blindly replay.
        recovered = await sdk.submit(payload(), cred, "recover")
        assert recovered.external_task_id == accepted_id
        assert (await sdk.cancel(accepted_id, cred)).state == "cancelled"
        assert (await sdk.poll(accepted_id, cred)).state == "cancelled"
        with closing(sqlite3.connect(db)) as conn:
            assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expected",
    [
        (429, ProviderRateLimited),
        (401, ProviderUnauthorized),
        (503, ProviderOutcomeUnknown),
        (422, ProviderRejected),
        (200, ProviderOutcomeUnknown),
    ],
)
async def test_safe_error_classification(status: int, expected: type[Exception]) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, text="fixture-secret", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://mock.test"
    ) as client:
        with pytest.raises(expected) as err:
            await adapter(client).submit(payload(), credentials(), "one")
        assert "fixture-secret" not in str(err.value) and calls == 1


def test_poll_result_invariant() -> None:
    with pytest.raises(ValidationError):
        PollResult(state="succeeded")
    with pytest.raises(ValidationError):
        PollResult(state="failed", result_refs=("unexpected",))


@pytest.mark.asyncio
async def test_manifest_v2_public_input_matches_upstream(tmp_path: Path) -> None:
    from ai_api.services.generation import GenerationService
    from ai_api.types.dataclasses.generation import CatalogRoute
    from jsonschema import Draft202012Validator

    app = create_app(store_path=tmp_path / "jobs.sqlite3", test_key="fixture-only")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://mock.test"
    ) as client:
        sdk = adapter(client)
        assert sdk.manifest().manifest_version == 2
        for capability in sdk.manifest().models:
            params = {"prompt": "Sunset"}
            if capability.operation == "text-to-video":
                params["duration"] = 5
            schema = capability.input_schema
            route = CatalogRoute(
                id=uuid4(),
                model_id=uuid4(),
                model_slug="fixture",
                model_name="Fixture",
                provider_id=uuid4(),
                provider="mock",
                provider_name="Mock",
                operation=capability.operation,
                manifest_digest="a" * 64,
                input_schema=schema,
                price_rule_id=uuid4(),
                price_version=1,
                pricing={"credits": 30},
                valid_until=None,
            )
            assert GenerationService._matches_schema(route, params)
            assert Draft202012Validator(schema).is_valid(params)
            cred = credentials()
            request = SubmitPayload(
                operation=capability.operation,
                external_model_id=capability.external_model_id,
                payload=params,
            )
            first = await sdk.submit(request, cred, "same")
            # Mapping order is not an idempotency difference.
            reordered = request.model_copy(update={"payload": dict(reversed(list(params.items())))})
            assert await sdk.submit(reordered, cred, "same") == first
            with pytest.raises(ProviderRejected):
                await sdk.submit(
                    request.model_copy(update={"payload": {"input_ref": "legacy"}}), cred, "legacy"
                )
        with pytest.raises(ProviderRejected):
            await sdk.submit(
                SubmitPayload(
                    operation="text-to-video",
                    external_model_id="mock-text-to-video",
                    payload={"prompt": "Sunset", "duration": 11},
                ),
                credentials(),
                "invalid",
            )
