import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from ai_api.errors.attempt_claims import (
    AttemptClaimError,
    AttemptClaimUnavailable,
    InvalidMediaUpload,
    MediaClaimDenied,
    MediaUploadBusy,
    MediaUploadTooLarge,
)
from ai_api.errors.service_auth import InvalidServiceSession, ServiceAuthError
from ai_api.handlers.errors import identity_error
from ai_api.middleware.request_id import request_id_middleware
from ai_api.routes.attempts.dependencies import get_media_upload_service
from ai_api.routes.attempts.router import router
from ai_api.routes.service_auth.dependencies import get_service_identity
from ai_api.services.media_upload import MediaUploadService
from ai_api.types.dataclasses.media import MediaTarget
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_http.base import BaseHTTPClient
from ai_provider_sdk.control import ControlClient
from ai_provider_sdk.errors import ControlConflict, ControlRejected, ControlUnavailable
from ai_provider_sdk.types.dtos import DownloadedMedia, MediaBatch
from ai_storage.errors import InvalidMedia, MediaStorageConflict, MediaStorageUnavailable
from ai_types.dtos.v1.attempts import SubmitIntentRequest
from ai_types.dtos.v1.media import MediaClaim
from anyio import CapacityLimiter
from fastapi import FastAPI
from pydantic import SecretStr
from starlette.middleware.base import BaseHTTPMiddleware


@pytest.fixture
def binding():
    identity = ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider="mock")
    claim = MediaClaim(
        generation_id=uuid4(),
        attempt_id=uuid4(),
        account_id=uuid4(),
        instance_id=uuid4(),
        fence=4,
        external_task_id="fixture",
        result_count=2,
    )
    request = SubmitIntentRequest.model_validate(
        claim.model_dump(include={"generation_id", "attempt_id", "instance_id", "fence"})
    )
    target = MediaTarget(user_id=uuid4(), operation="text-to-image", result_count=2)
    return identity, claim, request, target


async def chunks(*parts):
    for part in parts:
        yield part


def fixture_service(binding):
    identity, claim, request, target = binding
    staging = AsyncMock()
    staging.authorize.return_value = target
    staging.stage.return_value = True
    limiter = CapacityLimiter(1)
    return MediaUploadService(staging=staging, limiter=limiter), staging, limiter


@pytest.mark.parametrize(
    "declared,length,error",
    [
        ("1,2", "3", None),
        ("1,2", "4", InvalidMediaUpload),
        ("0,2", "2", InvalidMediaUpload),
        ("-1", "1", InvalidMediaUpload),
        ("1,,2", "3", InvalidMediaUpload),
        ("1", "1e0", InvalidMediaUpload),
        ("1,１", "2", InvalidMediaUpload),
        ("67108865", "67108865", MediaUploadTooLarge),
        ("1," * 16 + "1", "17", InvalidMediaUpload),
    ],
)
def test_length_header(declared, length, error):
    if error:
        with pytest.raises(error):
            MediaUploadService.lengths(declared=declared, content_length=length)
    else:
        assert MediaUploadService.lengths(declared=declared, content_length=length) == (1, 2)


@pytest.mark.asyncio
async def test_stream_splits_across_chunks(binding):
    identity, _, request, _ = binding
    service, staging, limiter = fixture_service(binding)
    assert (
        await service.upload(
            identity=identity,
            request=request,
            lengths=(3, 2),
            content_type="image/png",
            stream=chunks(b"a", b"bcD", b"E", b""),
        )
        is True
    )
    outputs = staging.stage.await_args.kwargs["outputs"]
    assert tuple(x.data for x in outputs) == (b"abc", b"DE")
    assert limiter.borrowed_tokens == 0
    staging.stage.return_value = False
    assert (
        await service.upload(
            identity=identity,
            request=request,
            lengths=(3, 2),
            content_type="image/png",
            stream=chunks(b"abcDE"),
        )
        is False
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["short", "long", "wrong_count", "wrong_type", "denied"])
async def test_bad_body_never_staged(binding, mode):
    identity, _, request, _ = binding
    service, staging, limiter = fixture_service(binding)
    lengths = (3, 2) if mode != "wrong_count" else (5,)
    body = {"short": b"abcd", "long": b"abcdef"}.get(mode, b"abcde")
    if mode == "denied":
        staging.authorize.side_effect = MediaClaimDenied()

    async def stream():
        if mode in ("denied", "wrong_count", "wrong_type"):
            pytest.fail("unauthorized stream consumed")
        yield body

    with pytest.raises(MediaClaimDenied if mode == "denied" else InvalidMediaUpload):
        await service.upload(
            identity=identity,
            request=request,
            lengths=lengths,
            content_type="video/mp4" if mode == "wrong_type" else "image/png",
            stream=stream(),
        )
    staging.stage.assert_not_awaited()
    assert limiter.borrowed_tokens == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cause,error",
    [
        (InvalidMedia, InvalidMediaUpload),
        (MediaStorageConflict, MediaClaimDenied),
        (MediaStorageUnavailable, AttemptClaimUnavailable),
    ],
)
async def test_storage_error_is_sanitized(binding, cause, error):
    identity, _, request, _ = binding
    service, staging, limiter = fixture_service(binding)
    staging.stage.side_effect = cause("fixture-secret")
    with pytest.raises(error) as exc:
        await service.upload(
            identity=identity,
            request=request,
            lengths=(3, 2),
            content_type="image/png",
            stream=chunks(b"abcde"),
        )
    assert "fixture-secret" not in str(exc.value)
    assert limiter.borrowed_tokens == 0


@pytest.mark.asyncio
async def test_busy_rejects_before_read(binding):
    identity, _, request, _ = binding
    service, staging, limiter = fixture_service(binding)
    started, finish = asyncio.Event(), asyncio.Event()

    async def slow():
        started.set()
        await finish.wait()
        yield b"abcde"

    args = dict(identity=identity, request=request, lengths=(3, 2), content_type="image/png")
    task = asyncio.create_task(service.upload(**args, stream=slow()))
    await started.wait()
    try:
        with pytest.raises(MediaUploadBusy):
            await service.upload(**args, stream=chunks(b"abcde"))
        assert staging.authorize.await_count == 1
    finally:
        finish.set()
        assert await task is True
    assert limiter.borrowed_tokens == 0


@pytest.mark.asyncio
async def test_read_timeout_releases_capacity(binding, monkeypatch):
    monkeypatch.setattr("ai_api.services.media_upload.MEDIA_UPLOAD_READ_TIMEOUT", 0.001)
    identity, _, request, _ = binding
    service, staging, limiter = fixture_service(binding)

    async def slow():
        await asyncio.sleep(1)
        yield b"abcde"

    with pytest.raises(InvalidMediaUpload):
        await service.upload(
            identity=identity,
            request=request,
            lengths=(3, 2),
            content_type="image/png",
            stream=slow(),
        )
    staging.stage.assert_not_awaited()
    assert limiter.borrowed_tokens == 0


@pytest.mark.asyncio
async def test_sdk_http_upload_and_replay(binding):
    identity, claim, request, _ = binding
    service, staging, _ = fixture_service(binding)
    app = FastAPI(
        exception_handlers={AttemptClaimError: identity_error, ServiceAuthError: identity_error}
    )
    app.add_middleware(BaseHTTPMiddleware, dispatch=request_id_middleware)
    app.include_router(router)
    app.dependency_overrides.update(
        {get_service_identity: lambda: identity, get_media_upload_service: lambda: service}
    )

    @app.post("/internal/v1/auth/exchange")
    async def exchange():
        return {
            "access_token": "svc_" + "a" * 43,
            "refresh_token": "svr_" + "b" * 43,
            "expires_in": 300,
            "refresh_expires_in": 3600,
            "token_type": "Bearer",
        }

    batch = MediaBatch(
        claim=claim,
        outputs=(
            DownloadedMedia(content_type="image/png", data=b"abc"),
            DownloadedMedia(content_type="image/png", data=b"de"),
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://control.test"
    ) as http:
        client = ControlClient(
            http=BaseHTTPClient(client=http),
            service_id=identity.id,
            bootstrap_secret=SecretStr("fixture-bootstrap"),
        )
        await client.authenticate()
        assert (await client.stage_media(batch)).recorded is True
        assert staging.stage.await_args.kwargs["request"] == request
        assert tuple(x.data for x in staging.stage.await_args.kwargs["outputs"]) == (b"abc", b"de")
        staging.stage.return_value = False
        assert (await client.stage_media(batch)).recorded is False
        staging.authorize.side_effect = MediaClaimDenied()
        with pytest.raises(ControlConflict):
            await client.stage_media(batch)
        assert staging.stage.await_count == 2

        async def deny():
            raise InvalidServiceSession()

        app.dependency_overrides[get_service_identity] = deny
        result = await http.post(
            "/internal/v1/attempts/media-stage",
            params=request.model_dump(mode="json"),
            content=b"abcde",
            headers={"Content-Type": "image/png", "X-Media-Lengths": "3,2"},
        )
        assert result.status_code == 401
        assert staging.stage.await_count == 2


@pytest.mark.asyncio
async def test_sdk_does_not_follow_redirect_or_retry(binding):
    identity, claim, _, _ = binding
    seen = []

    async def handler(request):
        seen.append(request.url.host)
        if request.url.path.endswith("/exchange"):
            return httpx.Response(
                200,
                json={
                    "access_token": "svc_" + "a" * 43,
                    "refresh_token": "svr_" + "b" * 43,
                    "expires_in": 300,
                    "refresh_expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        assert request.headers["content-length"] == "2"
        assert request.headers["authorization"].startswith("Bearer svc_")
        assert await request.aread() == b"ab"
        return httpx.Response(307, headers={"Location": "https://other.invalid/"})

    batch = MediaBatch(
        claim=claim,
        outputs=(
            DownloadedMedia(content_type="image/png", data=b"a"),
            DownloadedMedia(content_type="image/png", data=b"b"),
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://control.test",
        follow_redirects=True,
    ) as http:
        client = ControlClient(
            http=BaseHTTPClient(client=http),
            service_id=identity.id,
            bootstrap_secret=SecretStr("fixture-bootstrap"),
        )
        await client.authenticate()
        with pytest.raises(ControlUnavailable):
            await client.stage_media(batch)
        assert seen == ["control.test", "control.test"]
        mixed = batch.model_copy(
            update={
                "outputs": (batch.outputs[0], DownloadedMedia(content_type="video/mp4", data=b"b"))
            }
        )
        with pytest.raises(ControlRejected):
            await client.stage_media(mixed)
        assert len(seen) == 2
