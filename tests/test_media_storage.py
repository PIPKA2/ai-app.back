from base64 import b64decode, b64encode
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import boto3
import pytest
from ai_storage.errors import InvalidMedia, MediaStorageConflict, MediaStorageUnavailable
from ai_storage.media import S3MediaStore
from botocore.stub import Stubber


@pytest.fixture
def params():
    return dict(
        user_id=uuid4(),
        generation_id=uuid4(),
        attempt_id=uuid4(),
        output_index=0,
        data=b64decode(
            (
                Path(__file__).resolve().parents[1]
                / "services/providers/mock-upstream/src/image.b64"
            ).read_text()
        ),
        content_type="image/png",
    )


@pytest.fixture
def s3():
    client = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test"
    )
    try:
        yield client
    finally:
        client.close()


def requests(params):
    key = (
        f"users/{params['user_id']}/generations/{params['generation_id']}/"
        f"attempts/{params['attempt_id']}/0.png"
    )
    data = params["data"]
    checksum = b64encode(sha256(data).digest()).decode()
    put = dict(
        Bucket="fixture-bucket",
        Key=key,
        Body=data,
        ContentType="image/png",
        ContentLength=len(data),
        ChecksumSHA256=checksum,
        IfNoneMatch="*",
    )
    head = dict(Bucket="fixture-bucket", Key=key, ChecksumMode="ENABLED")
    response = dict(ContentLength=len(data), ContentType="image/png", ChecksumSHA256=checksum)
    return key, put, head, response


@pytest.mark.asyncio
@pytest.mark.parametrize("replay", [False, True])
async def test_conditional_put_and_checksum(s3, params, replay):
    key, put, head, response = requests(params)
    with Stubber(s3) as stub:
        if replay:
            stub.add_client_error(
                "put_object",
                service_error_code="PreconditionFailed",
                http_status_code=412,
                expected_params=put,
            )
        else:
            stub.add_response("put_object", {}, put)
        stub.add_response("head_object", response, head)
        result = await S3MediaStore(client=s3, bucket="fixture-bucket").stage(**params)
        assert result.key == key
        assert result.sha256 == sha256(params["data"]).hexdigest()
        stub.assert_no_pending_responses()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [("ChecksumSHA256", "different"), ("ContentLength", 1), ("ContentType", "text/html")],
)
async def test_mismatch_is_not_success(s3, params, field, value):
    _, put, head, response = requests(params)
    response[field] = value
    with Stubber(s3) as stub:
        stub.add_client_error(
            "put_object",
            service_error_code="PreconditionFailed",
            http_status_code=412,
            expected_params=put,
        )
        stub.add_response("head_object", response, head)
        with pytest.raises(MediaStorageConflict):
            await S3MediaStore(client=s3, bucket="fixture-bucket").stage(**params)


@pytest.mark.asyncio
async def test_upstream_error_does_not_leak_payload(s3, params):
    _, put, _, _ = requests(params)
    with Stubber(s3) as stub:
        stub.add_client_error(
            "put_object",
            service_error_code="AccessDenied",
            service_message="secret-fixture",
            http_status_code=403,
            expected_params=put,
        )
        with pytest.raises(MediaStorageUnavailable) as error:
            await S3MediaStore(client=s3, bucket="fixture-bucket").stage(**params)
        assert "secret-fixture" not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "override",
    [
        {"data": b"not a png"},
        {"content_type": "text/html"},
        {"output_index": 16},
        {"data": b""},
        {"data": b"\x00\x00\x00\xffftypisom1234", "content_type": "video/mp4"},
    ],
)
async def test_invalid_media_never_calls_storage(s3, params, override):
    with Stubber(s3):
        with pytest.raises(InvalidMedia):
            await S3MediaStore(client=s3, bucket="fixture-bucket").stage(**{**params, **override})
