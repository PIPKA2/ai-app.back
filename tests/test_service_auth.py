from hashlib import sha256
from secrets import token_urlsafe
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from ai_api.config.constants import SERVICE_ACCESS_TTL, SERVICE_AUTH_PREFIX, SERVICE_REFRESH_TTL
from ai_api.datasources.redis.repositories.service_sessions import ServiceSessionStore
from ai_api.errors.registry import RegistryError
from ai_api.errors.service_auth import (
    InvalidServiceCredentials,
    InvalidServiceSession,
    ServiceAuthError,
    ServiceAuthUnavailable,
)
from ai_api.handlers.errors import identity_error, validation_error
from ai_api.middleware.request_id import request_id_middleware
from ai_api.routes.registry import router as registry_router
from ai_api.routes.registry.dependencies import get_registry
from ai_api.routes.service_auth import router as auth_router
from ai_api.routes.service_auth.dependencies import get_service_auth
from ai_api.services.registry import RegistryService
from ai_api.services.service_auth import ServiceAuthService
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_api.types.dataclasses.service_auth import ServiceCredential, ServiceSession
from ai_types.dtos.v1.registry import InstanceLease
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient


def identity():
    return ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider="mock", auth_version=2)


@pytest.mark.asyncio
async def test_service_sessions_are_isolated_and_store_only_digests():
    redis = AsyncMock()
    redis.eval.return_value = 1
    store = ServiceSessionStore(redis_auth=redis)
    owner = identity()
    pair = await store.issue(service_id=owner.id, auth_version=owner.auth_version)
    args = redis.eval.await_args.args
    assert SERVICE_AUTH_PREFIX in args
    for token in (pair.access_token, pair.refresh_token):
        assert token not in args and token not in repr(pair)
        assert sha256(token.encode()).hexdigest() in args
    redis.eval.return_value = [str(owner.id).encode(), str(pair.session.session_id).encode(), b"2"]
    assert await store.resolve(pair.access_token) == pair.session
    redis.eval.reset_mock()
    for token in (pair.refresh_token, token_urlsafe(32), "aik_fake"):
        with pytest.raises(InvalidServiceSession):
            await store.resolve(token)
    redis.eval.assert_not_called()
    redis.eval.return_value = [
        str(owner.id).encode(),
        str(pair.session.session_id).encode(),
        b"2",
        b"300",
        b"3600",
    ]
    rotated = await store.rotate(pair.refresh_token)
    assert rotated.access_token != pair.access_token
    assert rotated.refresh_token != pair.refresh_token
    assert (rotated.expires_in, rotated.refresh_expires_in) == (
        SERVICE_ACCESS_TTL,
        SERVICE_REFRESH_TTL,
    )
    redis.eval.return_value = []
    with pytest.raises(InvalidServiceSession):
        await store.rotate(pair.refresh_token)
    redis.eval.side_effect = OSError("sensitive fixture")
    with pytest.raises(ServiceAuthUnavailable) as exc:
        await store.resolve(pair.access_token)
    assert "sensitive" not in str(exc.value)


@pytest.mark.asyncio
async def test_service_exchange_rechecks_version_and_revocation():
    owner = identity()
    record = ServiceCredential(identity=owner, enabled=True, bootstrap_hash="fixture-hash")
    repo, sessions, passwords = AsyncMock(), AsyncMock(), AsyncMock()
    repo.get.return_value = record
    passwords.verify.return_value = True
    service = ServiceAuthService(identities=repo, sessions=sessions, passwords=passwords)
    secret = token_urlsafe(32)
    await service.exchange(service_id=owner.id, bootstrap_secret=secret, ip="127.0.0.1")
    sessions.issue.assert_awaited_once_with(service_id=owner.id, auth_version=2)
    sessions.issue.reset_mock()
    repo.get.side_effect = [
        record,
        ServiceCredential(identity=owner, enabled=False, bootstrap_hash="fixture-hash"),
    ]
    with pytest.raises(InvalidServiceCredentials):
        await service.exchange(service_id=owner.id, bootstrap_secret=secret, ip="127.0.0.1")
    sessions.issue.assert_not_awaited()
    repo.get.side_effect = None
    old = ServiceSession(service_id=owner.id, session_id=uuid4(), auth_version=1)
    sessions.resolve.return_value = old
    repo.get.return_value = record
    with pytest.raises(InvalidServiceSession):
        await service.authenticate("fixture")
    sessions.revoke.assert_awaited_once_with(old)
    sessions.resolve.return_value = ServiceSession(
        service_id=owner.id, session_id=uuid4(), auth_version=2
    )
    assert await service.authenticate("fixture") == owner


def test_internal_routes_use_verified_identity_and_sanitized_errors():
    owner = identity()
    auth = AsyncMock()
    auth.authenticate.return_value = owner
    catalog = AsyncMock()
    registry = AsyncMock()
    registry.register.side_effect = lambda lease: lease
    service = RegistryService(catalog=catalog, registry=registry)
    app = FastAPI(
        exception_handlers={
            ServiceAuthError: identity_error,
            RegistryError: identity_error,
            RequestValidationError: validation_error,
        }
    )
    app.middleware("http")(request_id_middleware)
    app.include_router(auth_router)
    app.include_router(registry_router)
    app.dependency_overrides[get_service_auth] = lambda: auth
    app.dependency_overrides[get_registry] = lambda: service
    instance = uuid4()
    body = {
        "instance_id": str(instance),
        "adapter_version": "1.0",
        "ready": False,
        "manifest": {
            "provider": "mock",
            "protocol_version": 1,
            "manifest_version": 1,
            "models": [],
        },
    }
    with TestClient(app) as client:
        path = "/internal/v1/registry/register"
        missing = client.post(path, json=body)
        assert missing.status_code == 401
        assert missing.headers["Cache-Control"] == "no-store"
        catalog.discover.assert_not_awaited()
        headers = {"Authorization": "Bearer fixture"}
        bad = {**body, "manifest": {**body["manifest"], "provider": "other"}}
        assert client.post(path, json=bad, headers=headers).status_code == 403
        catalog.discover.assert_not_awaited()
        response = client.post(path, json=body, headers=headers)
        assert response.status_code == 200
        lease = InstanceLease.model_validate(response.json())
        assert lease.service_id == owner.id and lease.provider == owner.provider
        assert lease.auth_version == owner.auth_version
        assert catalog.discover.await_args.kwargs["identity"] == owner
        auth.authenticate.side_effect = InvalidServiceSession("do not leak")
        denied = client.post(path, json=body, headers=headers)
        assert denied.status_code == 401 and "do not leak" not in denied.text
        invalid = client.post(
            "/internal/v1/auth/exchange",
            json={"service_id": str(owner.id), "bootstrap_secret": "short-secret"},
        )
        assert invalid.status_code == 422 and "short-secret" not in invalid.text


@pytest.mark.asyncio
async def test_provision_and_rotation_hash_secret_and_never_pass_plaintext_to_repository():
    from ai_api.services.passwords import create_password_service
    from ai_api.services.service_auth import ServiceAdminService
    from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
    from ai_api.types.dataclasses.user import UserAccount
    from ai_api.types.dataclasses.user_sessions import SessionIdentity

    owner = identity()
    uid = uuid4()
    actor = AuthenticatedUser(
        user=UserAccount(id=uid, email="admin@example.test", status="active", role="admin"),
        session=SessionIdentity(user_id=uid, session_id=uuid4(), auth_version=0),
    )
    repo = AsyncMock()
    repo.provision.return_value = owner
    repo.rotate.return_value = owner
    passwords = create_password_service()
    svc = ServiceAdminService(identities=repo, passwords=passwords)
    first = await svc.provision(actor=actor, provider="mock", name="fixture")
    hashed = repo.provision.await_args.kwargs["bootstrap_hash"]
    assert hashed.startswith("$argon2id$")
    assert first.bootstrap_secret not in repr(first)
    assert first.bootstrap_secret not in repr(repo.provision.await_args)
    assert await passwords.verify(first.bootstrap_secret, hashed)
    second = await svc.rotate(actor=actor, service_id=owner.id)
    assert second.bootstrap_secret != first.bootstrap_secret
    assert await passwords.verify(
        second.bootstrap_secret, repo.rotate.await_args.kwargs["bootstrap_hash"]
    )
