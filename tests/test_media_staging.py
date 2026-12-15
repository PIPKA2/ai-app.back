from base64 import b64decode
from contextlib import asynccontextmanager, closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from shutil import which
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.media_staging import PostgreSQLMediaStaging
from ai_api.errors.attempt_claims import AttemptClaimUnavailable, MediaClaimDenied
from ai_api.services.media_staging import MediaStagingService
from ai_api.types.dataclasses.media import MediaTarget
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_storage.errors import InvalidMedia, MediaStorageUnavailable
from ai_storage.keys import MediaFormat
from ai_storage.media import S3MediaStore
from ai_storage.types.dataclasses.media import MediaPayload, StoredMedia
from ai_storage.validation import MediaValidator
from ai_types.dtos.v1.attempts import SubmitIntentRequest
from ai_types.dtos.v1.registry import InstanceLease
from PIL import Image
from sqlalchemy.exc import SQLAlchemyError


def fixture_bytes(name):
    return b64decode(
        (
            Path(__file__).resolve().parents[1]
            / "services/providers/mock-upstream/src"
            / f"{name}.b64"
        ).read_text()
    )


@pytest.mark.parametrize(
    "data",
    [b"\x89PNG\r\n\x1a\nfixture", fixture_bytes("image")[:-1], fixture_bytes("image") + b"junk"],
)
def test_png_rejects_partial_or_fake(data):
    with pytest.raises(InvalidMedia):
        MediaValidator().validate(data=data, content_type="image/png")


def test_png_full_decode():
    assert (
        MediaValidator().validate(data=fixture_bytes("image"), content_type="image/png")
        is MediaFormat.PNG
    )


def test_png_rejects_animated_and_pixel_limit(monkeypatch):
    stream = BytesIO()
    Image.new("RGB", (16, 16), "red").save(
        stream,
        format="PNG",
        save_all=True,
        append_images=[Image.new("RGB", (16, 16), "blue")],
        duration=100,
    )
    with pytest.raises(InvalidMedia):
        MediaValidator().validate(data=stream.getvalue(), content_type="image/png")
    monkeypatch.setattr("ai_storage.validation.MEDIA_MAX_PIXELS", 10)
    with pytest.raises(InvalidMedia):
        MediaValidator().validate(data=fixture_bytes("image"), content_type="image/png")


@pytest.mark.skipif(not which("ffmpeg") or not which("ffprobe"), reason="requires local FFmpeg")
def test_mp4_decodes_actual_frames_and_rejects_fake():
    data = fixture_bytes("video")
    assert MediaValidator().validate(data=data, content_type="video/mp4") is MediaFormat.MP4
    with pytest.raises(InvalidMedia):
        MediaValidator().validate(data=b"\x00\x00\x00\x10ftypisom1234", content_type="video/mp4")
    with pytest.raises(InvalidMedia):
        MediaValidator().validate(data=data[:64], content_type="video/mp4")


def test_missing_ffprobe_fails_closed():
    with pytest.raises(MediaStorageUnavailable):
        MediaValidator(ffprobe="/nonexistent/ffprobe").validate(
            data=fixture_bytes("video"), content_type="video/mp4"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["count", "mime", "data", "aggregate"])
async def test_batch_validation_precedes_put(bad, monkeypatch):
    good = MediaPayload(content_type="image/png", data=fixture_bytes("image"))
    second = {
        "count": good,
        "mime": MediaPayload(content_type="video/mp4", data=fixture_bytes("video")),
        "data": MediaPayload(content_type="image/png", data=b"\x89PNG\r\n\x1a\nfixture"),
        "aggregate": good,
    }[bad]
    if bad == "aggregate":
        monkeypatch.setattr("ai_storage.media.MAX_MEDIA_BYTES", len(good.data))
    client = MagicMock()
    with pytest.raises(InvalidMedia):
        await S3MediaStore(client=client, bucket="fixture-bucket").stage_batch(
            user_id=uuid4(),
            generation_id=uuid4(),
            attempt_id=uuid4(),
            outputs=(good, second),
            expected_count=1 if bad == "count" else 2,
            expected_content_type="image/png",
        )
    client.put_object.assert_not_called()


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
    request = SubmitIntentRequest(
        generation_id=uuid4(), attempt_id=uuid4(), instance_id=lease.instance_id, fence=4
    )
    target = MediaTarget(user_id=uuid4(), operation="text-to-image", result_count=1)
    data = fixture_bytes("image")
    output = MediaPayload(content_type="image/png", data=data)
    key = (
        f"users/{target.user_id}/generations/{request.generation_id}/"
        f"attempts/{request.attempt_id}/0.png"
    )
    stored = StoredMedia(
        key=key, content_type="image/png", size=len(data), sha256=sha256(data).hexdigest()
    )
    return identity, lease, request, target, output, stored


@pytest.mark.asyncio
async def test_service_authoritative_target_and_rechecks_lease(binding):
    identity, lease, request, target, output, stored = binding
    repository, leases, store = AsyncMock(), AsyncMock(), AsyncMock()
    repository.authorize.return_value = target
    leases.get_live.return_value = lease
    store.stage_batch.return_value = (stored,)
    repository.record.return_value = True
    service = MediaStagingService(repository=repository, leases=leases, store=store)
    assert await service.stage(identity=identity, request=request, outputs=(output,)) is True
    assert store.stage_batch.await_args.kwargs["user_id"] == target.user_id
    assert store.stage_batch.await_args.kwargs["expected_count"] == target.result_count
    assert leases.get_live.await_count == 2
    repository.record.assert_awaited_once_with(
        identity=identity, lease=lease, request=request, target=target, stored=(stored,)
    )
    leases.get_live.side_effect = [lease, None]
    repository.record.reset_mock()
    with pytest.raises(MediaClaimDenied):
        await service.stage(identity=identity, request=request, outputs=(output,))
    repository.record.assert_not_awaited()


class Sessions:
    def __init__(self, request, target, previous=(), fail=False):
        self.calls = []
        self.request = request
        self.target = target
        self.previous = previous
        self.fail = fail
        self.committed = False
        self.rolled_back = False

    @asynccontextmanager
    async def transaction(self):
        try:
            yield self
        except Exception:
            self.rolled_back = True
            raise
        else:
            self.committed = True

    async def execute(self, statement, params):
        self.calls.append((statement, params.copy()))
        result = MagicMock()
        if statement is queries.MEDIA_STAGE_LOCK_GENERATION:
            result.scalar_one_or_none.return_value = self.request.generation_id
        elif statement is queries.MEDIA_STAGE_BINDING:
            result.mappings.return_value.one_or_none.return_value = dict(
                user_id=self.target.user_id,
                operation=self.target.operation,
                result_count=self.target.result_count,
            )
        elif statement is queries.MEDIA_STAGE_RECEIPTS:
            result.mappings.return_value.all.return_value = self.previous
        elif statement is queries.MEDIA_STAGE_INSERT and self.fail:
            raise SQLAlchemyError("fixture")
        return result


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["new", "replay", "conflict", "db_failure"])
async def test_receipt_transaction(binding, mode):
    identity, lease, request, target, _, stored = binding
    previous = dict(
        output_index=0,
        object_key=stored.key,
        content_type=stored.content_type,
        byte_size=stored.size,
        sha256=bytes.fromhex(stored.sha256),
    )
    if mode == "conflict":
        previous["sha256"] = bytes(32)
    sessions = Sessions(
        request,
        target,
        [previous] if mode in ("replay", "conflict") else [],
        fail=mode == "db_failure",
    )
    repository = PostgreSQLMediaStaging(sessions=sessions)
    args = dict(identity=identity, lease=lease, request=request, target=target, stored=(stored,))
    if mode in ("conflict", "db_failure"):
        with pytest.raises(MediaClaimDenied if mode == "conflict" else AttemptClaimUnavailable):
            await repository.record(**args)
        assert sessions.rolled_back and not sessions.committed
    else:
        assert await repository.record(**args) is (mode == "new")
        assert sessions.committed
    statements = [q for q, _ in sessions.calls]
    assert statements[:3] == [
        queries.MEDIA_STAGE_LOCK_GENERATION,
        queries.MEDIA_STAGE_BINDING,
        queries.MEDIA_STAGE_RECEIPTS,
    ]
    assert (queries.MEDIA_STAGE_INSERT in statements) == (mode in ("new", "db_failure"))
    assert "a.fence = :fence" in str(queries.MEDIA_STAGE_BINDING)
    assert "a.lease_expires_at > clock_timestamp()" in str(queries.MEDIA_STAGE_BINDING)


@pytest.mark.asyncio
async def test_real_batch_store_and_receipt_service(binding):
    from base64 import b64encode

    import boto3
    from botocore.stub import Stubber

    identity, lease, request, target, output, stored = binding
    repository, leases = AsyncMock(), AsyncMock()
    repository.authorize.return_value = target
    repository.record.return_value = True
    leases.get_live.return_value = lease
    checksum = b64encode(bytes.fromhex(stored.sha256)).decode()
    with (
        closing(
            boto3.client(
                "s3",
                region_name="us-east-1",
                aws_access_key_id="test",
                aws_secret_access_key="test",
            )
        ) as client,
        Stubber(client) as stub,
    ):
        stub.add_response(
            "put_object",
            {},
            dict(
                Bucket="fixture-bucket",
                Key=stored.key,
                Body=output.data,
                ContentType=output.content_type,
                ContentLength=stored.size,
                ChecksumSHA256=checksum,
                IfNoneMatch="*",
            ),
        )
        stub.add_response(
            "head_object",
            dict(
                ContentLength=stored.size, ContentType=output.content_type, ChecksumSHA256=checksum
            ),
            dict(Bucket="fixture-bucket", Key=stored.key, ChecksumMode="ENABLED"),
        )
        service = MediaStagingService(
            repository=repository,
            leases=leases,
            store=S3MediaStore(client=client, bucket="fixture-bucket"),
        )
        assert await service.stage(identity=identity, request=request, outputs=(output,)) is True
        stub.assert_no_pending_responses()
    repository.record.assert_awaited_once_with(
        identity=identity, lease=lease, request=request, target=target, stored=(stored,)
    )
