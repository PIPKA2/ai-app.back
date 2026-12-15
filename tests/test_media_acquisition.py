from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.media import PostgreSQLMediaClaims
from ai_api.errors.attempt_claims import MediaClaimDenied
from ai_api.services.media import MediaClaimService
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_errors.http import RequestError, ResponseError
from ai_http.base import BaseHTTPClient
from ai_provider_sdk.client import BaseProviderClient
from ai_provider_sdk.errors import ProviderRejected, WorkerLeaseLost
from ai_provider_sdk.media import MediaExecutor
from ai_provider_sdk.types.dtos import CredentialContext, DownloadedMedia, PollResult
from ai_types.dtos.v1.attempts import SubmitCredentialResponse
from ai_types.dtos.v1.media import MediaClaim, MediaClaimRequest, MediaClaimResponse
from ai_types.dtos.v1.messages import SubmitPayload
from ai_types.dtos.v1.registry import InstanceLease
from mock_upstream.adapter import MockAdapter
from mock_upstream.app import create_app
from pydantic import SecretStr
from sqlalchemy.dialects.postgresql import dialect


@pytest.fixture
def binding():
    identity = ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider="mock")
    lease = InstanceLease(
        instance_id=uuid4(),
        service_id=identity.id,
        provider="mock",
        adapter_version="1.0",
        manifest_version=2,
        manifest_digest="a" * 64,
        ready=True,
    )
    claim = MediaClaim(
        generation_id=uuid4(),
        attempt_id=uuid4(),
        account_id=uuid4(),
        instance_id=lease.instance_id,
        fence=4,
        external_task_id=str(uuid4()),
        result_count=1,
    )
    return identity, lease, claim


class Sessions:
    def __init__(self, claim):
        self.calls = []
        self.values = {
            queries.MEDIA_LOCK_GENERATION: claim.generation_id,
            queries.MEDIA_LOCK_ATTEMPT: claim.attempt_id,
            queries.MEDIA_BIND_ATTEMPT: claim.model_dump(exclude={"instance_id"}),
        }

    @asynccontextmanager
    async def transaction(self):
        yield self
        self.calls.append(("commit", {}))

    async def execute(self, statement, params):
        self.calls.append((statement, params.copy()))
        result = MagicMock()
        result.scalar_one_or_none.return_value = self.values[statement]
        result.mappings.return_value.one_or_none.return_value = self.values[statement]
        return result


@pytest.mark.asyncio
async def test_claim_order_and_no_financial_writes(binding):
    identity, lease, claim = binding
    sessions = Sessions(claim)
    assert (
        await PostgreSQLMediaClaims(sessions=sessions).claim(identity=identity, lease=lease)
        == claim
    )
    assert [q for q, _ in sessions.calls] == [
        queries.MEDIA_LOCK_GENERATION,
        queries.MEDIA_LOCK_ATTEMPT,
        queries.MEDIA_BIND_ATTEMPT,
        "commit",
    ]
    assert sessions.calls[2][1]["lease_seconds"] == 180
    for statement in (
        queries.MEDIA_LOCK_GENERATION,
        queries.MEDIA_LOCK_ATTEMPT,
        queries.MEDIA_BIND_ATTEMPT,
    ):
        sql = str(statement.compile(dialect=dialect()))
        assert "'uploading'" in sql and "'succeeded'" in sql
        assert "external_task_id IS NOT NULL" in sql
    assert "fence = fence + 1" in str(queries.MEDIA_BIND_ATTEMPT)
    assert "SKIP LOCKED" in str(queries.MEDIA_LOCK_GENERATION)
    assert "(:phase = 'media'" in str(queries.AUTHORIZE_ATTEMPT_CREDENTIAL)
    assert "a.media_claimed_at IS NOT NULL" in str(queries.AUTHORIZE_ATTEMPT_CREDENTIAL)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["disabled", "rotated", "draining", "missing"])
async def test_lease_rechecked_before_return(binding, change):
    identity, lease, claim = binding
    repository, leases = AsyncMock(), AsyncMock()
    repository.claim.return_value = claim
    second = {
        "disabled": lease.model_copy(update={"ready": False}),
        "rotated": lease.model_copy(update={"auth_version": 2}),
        "draining": lease.model_copy(update={"ready": False, "draining": True}),
        "missing": None,
    }[change]
    leases.get_live.side_effect = [lease, second]
    with pytest.raises(MediaClaimDenied):
        await MediaClaimService(repository=repository, leases=leases).claim(
            identity=identity, request=MediaClaimRequest(instance_id=lease.instance_id)
        )
    repository.claim.assert_awaited_once()


@pytest.mark.asyncio
async def test_no_claim_returns_empty(binding):
    identity, lease, claim = binding
    sessions = Sessions(claim)
    sessions.values[queries.MEDIA_LOCK_GENERATION] = None
    assert (
        await PostgreSQLMediaClaims(sessions=sessions).claim(identity=identity, lease=lease) is None
    )
    assert len(sessions.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "https://example.invalid/media",
        "//example.invalid/media",
        "/a/../b",
        "/a%2fb",
        "/a?secret=foo",
    ],
)
async def test_rejects_untrusted_path_without_network(path):
    def handler(request):
        pytest.fail("untrusted path made a request")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://mock.test"
    ) as http:
        with pytest.raises(RequestError):
            await BaseHTTPClient(client=http).download(
                path=path,
                headers={},
                max_bytes=32,
                content_types=frozenset({"image/png"}),
                timeout_seconds=1,
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,headers,body,error",
    [
        (302, {"location": "https://other.invalid/secret"}, b"", ResponseError),
        (206, {"content-type": "image/png"}, b"a", ResponseError),
        (200, {"content-type": "text/html"}, b"a", RequestError),
        (200, {"content-type": "image/png", "content-encoding": "gzip"}, b"a", RequestError),
        (200, {"content-type": "image/png", "content-length": "100"}, b"a", RequestError),
        (200, {"content-type": "image/png", "content-length": "2"}, b"a", RequestError),
        (200, {"content-type": "image/png"}, b"a" * 33, RequestError),
    ],
)
async def test_rejects_bad_responses_and_never_redirects(status, headers, body, error):
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(status, headers=headers, content=body)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://mock.test", follow_redirects=True
    ) as http:
        with pytest.raises(error):
            await BaseHTTPClient(client=http).download(
                path="/v1/jobs/id/result",
                headers={"X-Key": "fixture"},
                max_bytes=32,
                content_types=frozenset({"image/png"}),
                timeout_seconds=1,
            )
    assert len(calls) == 1 and calls[0].host == "mock.test"


def executor(binding):
    _, lease, claim = binding
    control, adapter = AsyncMock(), AsyncMock()
    runtime = SimpleNamespace(lease=lease, require_ready=MagicMock())
    control.claim_media.return_value = MediaClaimResponse(claim=claim)
    control.media_credentials.return_value = SubmitCredentialResponse(
        account_id=claim.account_id, credential_version=1, api_key=SecretStr("fixture-key")
    )
    adapter.poll.return_value = PollResult(
        state="succeeded", result_refs=("https://untrusted.invalid/secret",)
    )
    adapter.download_result.return_value = DownloadedMedia(
        content_type="image/png", data=b"fixture"
    )
    return (
        MediaExecutor(runtime=runtime, control=control, adapter=adapter),
        control,
        adapter,
        runtime,
    )


@pytest.mark.asyncio
async def test_executor_never_forwards_result_url(binding):
    _, _, claim = binding
    service, control, adapter, runtime = executor(binding)
    result = await service.run_once()
    assert result.claim == claim and result.outputs[0].data == b"fixture"
    args = adapter.download_result.await_args.kwargs
    assert args["external_task_id"] == claim.external_task_id and args["output_index"] == 0
    assert "untrusted.invalid" not in repr(args)
    assert "fixture-key" not in repr(args)
    assert "fixture" not in repr(result.outputs[0])
    adapter.submit.assert_not_awaited()


@pytest.mark.asyncio
async def test_changed_count_denies_download(binding):
    service, _, adapter, _ = executor(binding)
    adapter.poll.return_value = PollResult(state="succeeded", result_refs=("first", "second"))
    with pytest.raises(ProviderRejected):
        await service.run_once()
    adapter.download_result.assert_not_awaited()


@pytest.mark.asyncio
async def test_lease_loss_denies_download(binding):
    service, _, adapter, runtime = executor(binding)

    async def lose(*args):
        runtime.lease = None
        return PollResult(state="succeeded", result_refs=("first",))

    adapter.poll.side_effect = lose
    with pytest.raises(WorkerLeaseLost):
        await service.run_once()
    adapter.download_result.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation,mime", [("text-to-image", "image/png"), ("text-to-video", "video/mp4")]
)
async def test_control_and_real_mock_download(binding, tmp_path, operation, mime):
    from base64 import b64decode, b64encode
    from contextlib import closing
    from hashlib import sha256
    from pathlib import Path

    import boto3
    from ai_api.routes.attempts.dependencies import (
        get_credential_broker,
        get_media_service,
        get_media_upload_service,
    )
    from ai_api.routes.attempts.router import router
    from ai_api.routes.service_auth.dependencies import get_service_identity
    from ai_api.services.media_staging import MediaStagingService
    from ai_api.services.media_upload import MediaUploadService
    from ai_api.types.dataclasses.credential_broker import CredentialGrant
    from ai_api.types.dataclasses.credentials import ProviderSecrets
    from ai_api.types.dataclasses.media import MediaTarget
    from ai_api.types.enums.credential_broker import CredentialPhase
    from ai_provider_sdk.control import ControlClient
    from ai_storage.media import S3MediaStore
    from anyio import CapacityLimiter
    from botocore.stub import Stubber
    from fastapi import FastAPI

    identity, lease, claim = binding
    upstream = create_app(store_path=tmp_path / "jobs.sqlite3", test_key="fixture-key")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=upstream), base_url="http://mock.test"
    ) as http:
        adapter = MockAdapter(client=BaseProviderClient(http=BaseHTTPClient(client=http)))
        credential = CredentialContext(
            account_id=claim.account_id, credential_version=1, api_key=SecretStr("fixture-key")
        )
        submitted = await adapter.submit(
            SubmitPayload(
                operation=operation,
                external_model_id=f"mock-{operation}",
                payload={"prompt": "fixture"},
            ),
            credential,
            "once",
        )
        claim = claim.model_copy(update={"external_task_id": submitted.external_task_id})
        for _ in range(3):
            result = await adapter.poll(claim.external_task_id, credential)
        assert result.state == "succeeded"
        app = FastAPI()
        app.include_router(router)
        repository, leases, broker = AsyncMock(), AsyncMock(), AsyncMock()
        repository.claim.return_value = claim
        leases.get_live.return_value = lease
        broker.issue.return_value = CredentialGrant(
            account_id=claim.account_id,
            credential_version=1,
            secrets=ProviderSecrets(api_key=SecretStr("fixture-key")),
        )
        staging_repository = AsyncMock()
        target = MediaTarget(user_id=uuid4(), operation=operation, result_count=1)
        staging_repository.authorize.return_value = target
        staging_repository.record.return_value = True
        fixture = b64decode(
            (
                Path(__file__).resolve().parents[1]
                / "services/providers/mock-upstream/src"
                / ("image.b64" if mime == "image/png" else "video.b64")
            ).read_text()
        )
        key = (
            f"users/{target.user_id}/generations/{claim.generation_id}/attempts/{claim.attempt_id}/0."
            + ("png" if mime == "image/png" else "mp4")
        )
        checksum = b64encode(sha256(fixture).digest()).decode("ascii")
        app.dependency_overrides.update(
            {
                get_service_identity: lambda: identity,
                get_media_service: lambda: MediaClaimService(repository=repository, leases=leases),
                get_credential_broker: lambda: broker,
            }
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

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://control.test"
        ) as control_http:
            client = ControlClient(
                http=BaseHTTPClient(client=control_http),
                service_id=identity.id,
                bootstrap_secret=SecretStr("fixture-bootstrap"),
            )
            await client.authenticate()
            runtime = SimpleNamespace(lease=lease, require_ready=MagicMock())
            executor = MediaExecutor(runtime=runtime, control=client, adapter=adapter)
            with (
                closing(
                    boto3.client(
                        "s3",
                        region_name="us-east-1",
                        aws_access_key_id="test",
                        aws_secret_access_key="test",
                    )
                ) as storage,
                Stubber(storage) as stub,
            ):
                stub.add_response(
                    "put_object",
                    {},
                    dict(
                        Bucket="fixture-bucket",
                        Key=key,
                        Body=fixture,
                        ContentType=mime,
                        ContentLength=len(fixture),
                        ChecksumSHA256=checksum,
                        IfNoneMatch="*",
                    ),
                )
                stub.add_response(
                    "head_object",
                    dict(ContentLength=len(fixture), ContentType=mime, ChecksumSHA256=checksum),
                    dict(Bucket="fixture-bucket", Key=key, ChecksumMode="ENABLED"),
                )
                upload = MediaUploadService(
                    staging=MediaStagingService(
                        repository=staging_repository,
                        leases=leases,
                        store=S3MediaStore(client=storage, bucket="fixture-bucket"),
                    ),
                    limiter=CapacityLimiter(1),
                )
                app.dependency_overrides[get_media_upload_service] = lambda: upload
                assert (await executor.run_and_stage_once()).recorded is True
                stub.assert_no_pending_responses()
            assert staging_repository.authorize.await_count == 2
            stored = staging_repository.record.await_args.kwargs["stored"][0]
            assert stored.key == key and stored.sha256 == sha256(fixture).hexdigest()
            assert broker.issue.await_args.kwargs["claim"].phase is CredentialPhase.MEDIA


def test_media_routes_are_control_only():
    pytest.importorskip("redis")
    from ai_api.app import create_control, create_gateway

    paths = {
        "/internal/v1/attempts/media-claim",
        "/internal/v1/attempts/media-credentials",
        "/internal/v1/attempts/media-stage",
    }
    assert paths <= set(create_control().openapi()["paths"])
    assert not paths & set(create_gateway().openapi()["paths"])


@pytest.mark.asyncio
async def test_stream_without_length_is_bounded_and_closed():
    class Stream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield b"a" * 65536
            yield b"b" * 65536
            pytest.fail("read beyond size limit")

        async def aclose(self):
            self.closed = True

    stream = Stream()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, headers={"content-type": "image/png"}, stream=stream)
        ),
        base_url="https://mock.test",
    ) as http:
        with pytest.raises(RequestError):
            await BaseHTTPClient(client=http).download(
                path="/result",
                headers={},
                max_bytes=65536,
                content_types=frozenset({"image/png"}),
                timeout_seconds=1,
            )
    assert stream.closed
