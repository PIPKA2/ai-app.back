from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from ai_api.types.dataclasses.subscriptions import Subscription
from ai_api.types.enums.subscriptions import SubscriptionStatus
from ai_infra.storage import ensure_private_bucket
from ai_storage.keys import MediaFormat, output_key
from botocore.exceptions import ClientError


def test_output_key_is_deterministic_and_attempt_scoped() -> None:
    args = dict(
        user_id=uuid4(),
        generation_id=uuid4(),
        attempt_id=uuid4(),
        output_index=0,
        media_format=MediaFormat.MP4,
    )
    key = output_key(**args)
    assert key == output_key(**args)
    assert key.endswith("/0.mp4")
    assert str(args["user_id"]) in key
    assert key != output_key(**{**args, "attempt_id": uuid4()})
    with pytest.raises(ValueError):
        output_key(**{**args, "output_index": -1})
    with pytest.raises(TypeError):
        output_key(**{**args, "media_format": "../secret"})


def test_bucket_provisioning_is_idempotent() -> None:
    client = MagicMock()
    client.head_bucket.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadBucket")
    client.get_bucket_policy.side_effect = ClientError(
        {"Error": {"Code": "NoSuchBucketPolicy"}}, "GetBucketPolicy"
    )
    ensure_private_bucket(client=client, bucket="user-generations")
    client.create_bucket.assert_called_once_with(Bucket="user-generations")
    client.get_bucket_policy.assert_called_once_with(Bucket="user-generations")
    client.reset_mock()
    client.head_bucket.side_effect = None
    ensure_private_bucket(client=client, bucket="user-generations")
    client.create_bucket.assert_not_called()
    client.head_bucket.side_effect = ClientError({"Error": {"Code": "403"}}, "HeadBucket")
    with pytest.raises(ClientError):
        ensure_private_bucket(client=client, bucket="user-generations")
    client.create_bucket.assert_not_called()


def test_subscription_entitlement_expires_even_if_status_stale() -> None:
    now = datetime.now(UTC)
    args = dict(
        id=uuid4(),
        user_id=uuid4(),
        plan_id=uuid4(),
        period_start=now,
        period_end=now + timedelta(days=30),
        cancel_at_period_end=True,
        version=0,
    )
    active = Subscription(status=SubscriptionStatus.ACTIVE, **args)
    assert active.is_entitled(at=now)
    assert not active.is_entitled(at=args["period_end"])
    assert not Subscription(status=SubscriptionStatus.PAST_DUE, **args).is_entitled(at=now)


def test_analytics_schema_contains_no_authoritative_financial_or_secret_columns() -> None:
    root = Path(__file__).resolve().parents[1] / "services/infra/clickhouse/migrations"
    sql = "\n".join(p.read_text() for p in root.glob("*.sql"))
    assert "analytics.generation_events" in sql and "analytics.worker_task_events" in sql
    assert "ORDER BY (occurred_at, event_id)" in sql
    for term in (
        "password",
        "access_token",
        "refresh_token",
        "available_balance",
        "reserved_balance",
        "password_hash",
        "ciphertext",
        "wrapped_dek",
        "payment",
        "prompt",
        "url",
    ):
        assert term not in sql.lower()
    for path in root.glob("*.sql"):
        if path.name == "0006_provider_health_events.sql":
            assert "balance Nullable(Decimal(24, 8))" in path.read_text()
        else:
            assert "balance" not in path.read_text().lower()


@pytest.mark.asyncio
async def test_provider_tokens_encrypted_and_scoped() -> None:
    from unittest.mock import AsyncMock

    from ai_api.datasources.redis.repositories.provider_sessions import (
        ProviderSessionScope,
        ProviderSessionStore,
        ProviderTokenCipher,
    )
    from cryptography.exceptions import InvalidTag
    from pydantic import SecretStr

    redis = MagicMock()
    redis.eval = AsyncMock(return_value=1)
    redis.get = AsyncMock()
    cipher = ProviderTokenCipher(key=b"\x01" * 32)
    store = ProviderSessionStore(redis_auth=redis, cipher=cipher)
    scope = ProviderSessionScope(provider_id=uuid4(), account_id=uuid4(), credential_version=1)
    assert await store.install_initial(
        scope=scope,
        access=SecretStr("fixture-access"),
        refresh=SecretStr("fixture-refresh"),
        access_ttl=30,
        refresh_ttl=90,
    )
    args = redis.eval.call_args.args
    assert args[1] == 3
    assert args[2] == f"{scope.prefix}:access"
    assert args[3] == f"{scope.prefix}:refresh"
    assert b"fixture-access" not in args[5]
    assert b"fixture-refresh" not in args[6]
    redis.get.return_value = args[5]
    token = await store.get_access(scope=scope)
    assert token is not None and token.get_secret_value() == "fixture-access"
    other = ProviderSessionScope(
        provider_id=scope.provider_id, account_id=uuid4(), credential_version=1
    )
    with pytest.raises(InvalidTag):
        await store.get_access(scope=other)
    redis.eval.return_value = 0
    assert not await store.install_initial(
        scope=scope,
        access=SecretStr("fixture-access"),
        refresh=SecretStr("fixture-refresh"),
        access_ttl=30,
        refresh_ttl=90,
    )
