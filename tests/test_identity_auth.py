from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256
from secrets import token_urlsafe
from typing import cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from ai_api.app import create_control, create_gateway
from ai_api.datasources.postgresql.uow import UnitOfWorkFactory
from ai_api.datasources.redis.repositories.user_sessions import UserSessionStore
from ai_api.dependencies.security import get_api_key_service, get_identity_service
from ai_api.errors.identity import AuthUnavailable, InvalidCredentials, InvalidSession
from ai_api.services.identity import IdentityService
from ai_api.services.passwords import create_password_service
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.identity import LoginIdentity
from ai_api.types.dataclasses.resources import Resources
from ai_api.types.dataclasses.uow import UnitOfWork
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity, TokenPair
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError


@pytest.mark.asyncio
async def test_password_argon2_and_dummy_verification() -> None:
    passwords = create_password_service()
    password = "test-password-not-a-secret"
    encoded = await passwords.hash(password)
    assert encoded.startswith("$argon2id$") and password not in encoded
    assert await passwords.verify(password, encoded)
    assert not await passwords.verify("incorrect", encoded)
    assert not await passwords.verify(password, None)


@pytest.mark.asyncio
async def test_session_store_digests_and_failure_contract() -> None:
    client = AsyncMock()
    client.eval.return_value = 1
    store = UserSessionStore(redis_auth=client)
    user_id = uuid4()
    pair = await store.issue(user_id=user_id, auth_version=3)
    args = client.eval.await_args.args
    assert pair.access_token != pair.refresh_token
    for token in (pair.access_token, pair.refresh_token):
        assert token not in repr(pair)
        assert token not in args
        assert sha256(token.encode()).hexdigest() in args
    client.eval.return_value = [str(user_id).encode(), str(pair.identity.session_id).encode(), b"3"]
    assert await store.resolve(pair.access_token) == pair.identity
    client.eval.return_value = [
        str(user_id).encode(),
        str(pair.identity.session_id).encode(),
        b"3",
        900,
        1800,
    ]
    rotated = await store.rotate(pair.refresh_token)
    assert rotated.access_token != pair.access_token
    assert rotated.refresh_expires_in == 1800
    client.eval.return_value = []
    with pytest.raises(InvalidSession):
        await store.resolve(pair.access_token)
    client.eval.side_effect = ConnectionError("fixture-dsn")
    with pytest.raises(AuthUnavailable):
        await store.resolve(pair.access_token)
    client.eval.reset_mock()
    with pytest.raises(InvalidSession):
        await store.resolve("not-a-valid-token")
    client.eval.assert_not_called()


@pytest.mark.asyncio
async def test_registration_transaction_and_suspended_user() -> None:
    users, wallets, sessions, passwords = (AsyncMock() for _ in range(4))
    users.create.return_value = True
    passwords.hash.return_value = "fixture-hash"
    passwords.verify.return_value = True
    events: list[str] = []

    class FakeUow:
        @asynccontextmanager
        async def open(self) -> AsyncIterator[UnitOfWork]:
            events.append("begin")
            try:
                yield UnitOfWork(
                    api_keys=AsyncMock(),
                    users=users,
                    wallets=wallets,
                    subscriptions=AsyncMock(),
                    provider_accounts=AsyncMock(),
                    ledger=AsyncMock(),
                    holds=AsyncMock(),
                    generation_charges=AsyncMock(),
                    generations=AsyncMock(),
                )
            except Exception:
                events.append("rollback")
                raise
            else:
                events.append("commit")

    service = IdentityService(
        uow=cast(UnitOfWorkFactory, FakeUow()), sessions=sessions, passwords=passwords
    )
    user = await service.register(
        email="EXAMPLE@example.test", password="password-fixture", ip="test"
    )
    assert events == ["begin", "commit"]
    users.create.assert_awaited_once_with(
        user_id=user.id, email="example@example.test", password_hash="fixture-hash"
    )
    assert wallets.create.await_args.kwargs["user_id"] == user.id
    users.audit.assert_awaited_once_with(user_id=user.id, event_type="registered")
    users.credentials.return_value = LoginIdentity(
        user=UserAccount(id=user.id, email=user.email, status="suspended", role="user"),
        password_hash="fixture-hash",
    )
    with pytest.raises(InvalidCredentials):
        await service.login(email=user.email, password="password-fixture", ip="test")
    sessions.issue.assert_not_awaited()
    identity = SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0)
    sessions.resolve.return_value = identity
    users.get.return_value = UserAccount(
        id=user.id, email=user.email, status="active", role="user", auth_version=1
    )
    with pytest.raises(InvalidSession):
        await service.authenticate(token_urlsafe(32))
    sessions.revoke.assert_awaited_once_with(identity)


@asynccontextmanager
async def no_resources() -> AsyncIterator[Resources]:
    yield cast(Resources, object())


def test_identity_routes_and_error_redaction() -> None:
    user = UserAccount(id=uuid4(), email="fixture@example.com", status="active", role="user")
    identity = SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0)
    pair = TokenPair(
        access_token=token_urlsafe(32),
        refresh_token=token_urlsafe(32),
        expires_in=900,
        refresh_expires_in=86400,
        identity=identity,
    )
    service = AsyncMock(spec=IdentityService)
    service.register.return_value = user
    service.login.return_value = pair
    service.refresh.return_value = pair
    service.authenticate.return_value = AuthenticatedUser(user=user, session=identity)
    app = create_gateway(resource_factory=no_resources)
    app.dependency_overrides[get_identity_service] = lambda: service
    app.dependency_overrides[get_api_key_service] = lambda: AsyncMock()
    with TestClient(app) as client:
        payload = {"email": "fixture@example.com", "password": "fixture-password-long"}
        result = client.post("/v1/auth/register", json=payload)
        assert result.status_code == 201
        assert "password" not in result.text and "auth_version" not in result.text
        result = client.post("/v1/auth/login", json=payload)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        assert result.json()["access_token"] == pair.access_token
        assert (
            client.post("/v1/auth/refresh", json={"refresh_token": pair.refresh_token}).status_code
            == 200
        )
        assert client.get("/v1/me").status_code == 401
        headers = {"Authorization": f"Bearer {pair.access_token}"}
        assert client.get("/v1/me", headers=headers).json()["id"] == str(user.id)
        assert client.post("/v1/auth/logout", headers=headers).status_code == 204
        service.authenticate.side_effect = AuthUnavailable("private-redis-error")
        result = client.get("/v1/me", headers=headers)
        assert result.status_code == 503 and "private-redis-error" not in result.text
        service.login.side_effect = InvalidCredentials("private-password-error")
        result = client.post("/v1/auth/login", json=payload)
        assert result.status_code == 401 and "private-password-error" not in result.text
        result = client.post(
            "/v1/auth/register", json={"email": "invalid", "password": "secret-fixture"}
        )
        assert result.status_code == 422 and "secret-fixture" not in result.text
    with TestClient(create_control(resource_factory=no_resources)) as client:
        assert client.get("/v1/me").status_code == 404
