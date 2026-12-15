from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
import pytest
from ai_api.config.resources import AssetDownloadOptions, ResourceConfig
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.assets import PostgreSQLAssets
from ai_api.errors.assets import AssetUnavailable
from ai_api.errors.identity import ResourceNotFound
from ai_api.services.assets import AssetService
from ai_api.types.dataclasses.assets import GenerationAsset
from ai_storage.download import S3DownloadSigner
from ai_storage.errors import MediaStorageUnavailable
from ai_storage.keys import MediaFormat, output_key
from botocore.config import Config
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.exc import SQLAlchemyError


@pytest.fixture
def asset():
    user, generation, attempt = uuid4(), uuid4(), uuid4()
    return GenerationAsset(
        id=uuid4(),
        user_id=user,
        generation_id=generation,
        attempt_id=attempt,
        output_index=0,
        kind="video",
        content_type="video/mp4",
        object_key=output_key(
            user_id=user,
            generation_id=generation,
            attempt_id=attempt,
            output_index=0,
            media_format=MediaFormat.MP4,
        ),
        byte_size=82,
        sha256=b"a" * 32,
        created_at=datetime.now(UTC),
    )


@pytest.fixture
def context(asset):
    repo, signer = AsyncMock(), AsyncMock()
    repo.list_for_generation.return_value = (asset,)
    repo.get.return_value = asset
    signer.sign.return_value = "https://media.example.test/fixture?signature=fixture"
    return SimpleNamespace(
        repo=repo, signer=signer, service=AssetService(repository=repo, signer=signer)
    )


@pytest.mark.asyncio
async def test_owned_assets_and_download(asset, context):
    assert await context.service.list(user_id=asset.user_id, generation_id=asset.generation_id) == (
        asset,
    )
    context.signer.sign.assert_not_awaited()
    context.repo.list_for_generation.assert_awaited_once_with(
        user_id=asset.user_id, generation_id=asset.generation_id
    )
    assert (
        await context.service.download(user_id=asset.user_id, asset_id=asset.id)
        == context.signer.sign.return_value
    )
    context.repo.get.assert_awaited_once_with(user_id=asset.user_id, asset_id=asset.id)
    context.signer.sign.assert_awaited_once_with(
        key=asset.object_key, filename=f"{asset.id}.mp4", content_type="video/mp4", expires_in=300
    )


@pytest.mark.asyncio
async def test_owned_empty_vs_foreign(asset, context):
    context.repo.list_for_generation.return_value = ()
    assert (
        await context.service.list(user_id=asset.user_id, generation_id=asset.generation_id) == ()
    )
    context.repo.list_for_generation.return_value = None
    context.repo.get.return_value = None
    with pytest.raises(ResourceNotFound):
        await context.service.list(user_id=uuid4(), generation_id=asset.generation_id)
    with pytest.raises(ResourceNotFound):
        await context.service.download(user_id=uuid4(), asset_id=asset.id)
    context.signer.sign.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [
        dict(object_key="users/other/secret.mp4"),
        dict(kind="input"),
        dict(content_type="text/html"),
        dict(byte_size=0),
        dict(output_index=16),
        dict(sha256=b"bad"),
        dict(user_id=uuid4()),
        dict(id=uuid4()),
    ],
)
async def test_inconsistent_metadata_never_signed(asset, context, fields):
    context.repo.get.return_value = replace(asset, **fields)
    with pytest.raises(AssetUnavailable):
        await context.service.download(user_id=asset.user_id, asset_id=asset.id)
    context.signer.sign.assert_not_awaited()


@pytest.mark.asyncio
async def test_duplicate_output_and_wrong_generation_fail_closed(asset, context):
    for rows in [(asset, asset), (replace(asset, generation_id=uuid4()),)]:
        context.repo.list_for_generation.return_value = rows
        with pytest.raises(AssetUnavailable):
            await context.service.list(user_id=asset.user_id, generation_id=asset.generation_id)


@pytest.mark.asyncio
async def test_storage_optional_and_errors_sanitized(asset, context):
    service = AssetService(repository=context.repo, signer=None)
    assert await service.list(user_id=asset.user_id, generation_id=asset.generation_id) == (asset,)
    with pytest.raises(AssetUnavailable):
        await service.download(user_id=asset.user_id, asset_id=asset.id)
    context.signer.sign.side_effect = MediaStorageUnavailable("secret-fixture")
    with pytest.raises(AssetUnavailable) as error:
        await context.service.download(user_id=asset.user_id, asset_id=asset.id)
    assert "secret-fixture" not in str(error.value)
    context.repo.get.side_effect = SQLAlchemyError("secret-fixture")
    with pytest.raises(AssetUnavailable) as error:
        await service.download(user_id=asset.user_id, asset_id=asset.id)
    assert "secret-fixture" not in str(error.value)


@pytest.mark.asyncio
async def test_repository_distinguishes_empty_and_missing_and_bounds_results(asset):
    mapping = asdict(asset)
    result = Mock()
    session = AsyncMock()
    session.execute.return_value = result

    @asynccontextmanager
    async def open_session():
        yield session

    repo = PostgreSQLAssets(sessions=SimpleNamespace(session=open_session))
    params = dict(user_id=asset.user_id, generation_id=asset.generation_id)
    for rows, expected in [([], None), ([{"id": None}], ()), ([mapping], (asset,))]:
        result.mappings.return_value.all.return_value = rows
        assert await repo.list_for_generation(**params) == expected
        session.execute.assert_awaited_with(queries.ASSETS_BY_GENERATION, {**params, "limit": 17})
    result.mappings.return_value.all.return_value = [mapping] * 17
    with pytest.raises(AssetUnavailable):
        await repo.list_for_generation(**params)
    result.mappings.return_value.one_or_none.return_value = mapping
    assert await repo.get(user_id=asset.user_id, asset_id=asset.id) == asset
    session.execute.assert_awaited_with(
        queries.ASSET_BY_ID, {"user_id": asset.user_id, "asset_id": asset.id}
    )


def test_queries_require_owned_completed_ready_non_deleted_asset():
    for statement, params in [
        (queries.ASSET_BY_ID, {"asset_id", "user_id"}),
        (queries.ASSETS_BY_GENERATION, {"generation_id", "user_id", "limit"}),
    ]:
        compiled = statement.compile(dialect=dialect())
        assert set(compiled.params) == params
        assert all(
            fragment in str(compiled)
            for fragment in [
                "g.status = 'completed'",
                "t.status = 'succeeded'",
                "a.storage_state = 'ready'",
                "a.deleted_at IS NULL",
                "a.user_id",
                "g.user_id",
            ]
        )


@pytest.mark.asyncio
async def test_real_sigv4_presign_is_get_only_and_short_lived(asset):
    client = boto3.client(
        "s3",
        endpoint_url="https://media.example.test",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="fixture-only",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    try:
        url = await S3DownloadSigner(client=client, bucket="private-media").sign(
            key=asset.object_key,
            filename=f"{asset.id}.mp4",
            content_type="video/mp4",
            expires_in=300,
        )
    finally:
        client.close()
    parsed = urlsplit(url)
    assert parsed.scheme == "https" and parsed.hostname == "media.example.test"
    assert parsed.path == "/private-media/" + asset.object_key
    query = parse_qs(parsed.query)
    assert query["X-Amz-Expires"] == ["300"]
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert query["response-content-type"] == ["video/mp4"]
    assert query["response-content-disposition"] == [f'attachment; filename="{asset.id}.mp4"']
    assert "fixture-only" not in url


@pytest.mark.asyncio
async def test_signer_http_method_and_http_rejection(asset):
    client = Mock()
    client.generate_presigned_url.return_value = "http://internal.test/file?signature=test"
    with pytest.raises(MediaStorageUnavailable):
        await S3DownloadSigner(client=client, bucket="private-media").sign(
            key=asset.object_key, filename="result.mp4", content_type="video/mp4", expires_in=300
        )
    client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={
            "Bucket": "private-media",
            "Key": asset.object_key,
            "ResponseContentType": "video/mp4",
            "ResponseContentDisposition": 'attachment; filename="result.mp4"',
        },
        ExpiresIn=300,
        HttpMethod="GET",
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://minio:9000",
        "https://user:pass@media.test",
        "https://media.test/path",
        "https://media.test/?secret=1",
    ],
)
def test_download_origin_must_be_https_without_credentials_or_path(url):
    with pytest.raises(ValidationError):
        AssetDownloadOptions(
            endpoint_url=url, access_key="test", secret_key="test", bucket="private-media"
        )


def test_optional_nested_environment_configuration(monkeypatch):
    for name, value in dict(
        POSTGRES_HOST="postgres",
        POSTGRES_DB="app",
        POSTGRES_CORE_USER="core",
        POSTGRES_CORE_PASSWORD="fixture",
        REDIS_AUTH_HOST="auth",
        REDIS_AUTH_PASSWORD="fixture",
        REDIS_RUNTIME_HOST="runtime",
        REDIS_RUNTIME_PASSWORD="fixture",
    ).items():
        monkeypatch.setenv(name, value)
    assert ResourceConfig.from_env().asset_download is None
    for name, value in dict(
        ENDPOINT_URL="https://media.test",
        ACCESS_KEY="test",
        SECRET_KEY="fixture-secret",
        BUCKET="private-media",
    ).items():
        monkeypatch.setenv("ASSET_DOWNLOAD__" + name, value)
    settings = ResourceConfig.from_env()
    assert settings.asset_download.bucket == "private-media"
    assert "fixture-secret" not in repr(settings)


def test_gateway_assets_http_scope_and_no_store(asset, context):
    pytest.importorskip("redis")
    from ai_api.app import create_control, create_gateway
    from ai_api.dependencies.security import get_current_principal
    from ai_api.routes.assets.dependencies import get_asset_service
    from ai_api.types.dataclasses.api_keys import UserPrincipal
    from ai_api.types.dataclasses.user import UserAccount
    from ai_api.types.enums.identity import UserScope
    from fastapi.testclient import TestClient

    principal = UserPrincipal(
        user=UserAccount(
            id=asset.user_id, email="fixture@example.test", status="active", role="user"
        ),
        scopes=frozenset({UserScope.GENERATION_READ}),
    )
    app = create_gateway()
    app.dependency_overrides[get_current_principal] = lambda: principal
    app.dependency_overrides[get_asset_service] = lambda: context.service
    client = TestClient(app)
    path = f"/v1/generations/{asset.generation_id}/assets"
    response = client.get(path)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    record = response.json()["items"][0]
    assert set(record) == {
        "id",
        "output_index",
        "kind",
        "content_type",
        "byte_size",
        "sha256",
        "created_at",
    }
    assert "object_key" not in record and "download_url" not in record
    download = f"/v1/assets/{asset.id}/download"
    response = client.post(download)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"download_url": context.signer.sign.return_value, "expires_in": 300}
    context.repo.get.return_value = None
    assert client.post(download).status_code == 404
    principal = replace(principal, scopes=frozenset({UserScope.BILLING_READ}))
    assert client.post(download).status_code == 403
    assert context.signer.sign.await_count == 1
    assert "/v1/generations/{generation_id}/assets" not in create_control().openapi()["paths"]
    assert "/v1/assets/{asset_id}/download" not in create_control().openapi()["paths"]
