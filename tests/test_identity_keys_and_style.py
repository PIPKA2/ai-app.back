from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256
from typing import cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import Request

from ai_api.config.constants import API_KEY_LIMIT
from ai_api.config.constants import ERROR_MAPPING
from ai_api.errors.identity import (
    APIKeyLimitReached,
    IdentityError,
    InvalidCredentials,
    InvalidSession,
    RateLimited,
    ResourceNotFound,
)
from ai_api.types.enums.identity import UserScope
from ai_api.handlers.errors import identity_error
from ai_api.services.api_keys import APIKeyService
from ai_api.services.billing import BillingService
from ai_api.services.passwords import create_password_service
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.billing import WalletSnapshot
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.dataclasses.uow import UnitOfWork
from ai_api.types.dataclasses.wallet import WalletBalance
from ai_api.datasources.postgresql.uow import UnitOfWorkFactory


@pytest.mark.asyncio
async def test_mapping_headers_subclasses_and_redaction() -> None:
    class Derived(InvalidCredentials):
        pass

    request = Request({"type": "http", "state": {"request_id": "fixture"}})
    for exc, code, header in (
        (Derived("private-fixture"), 401, ("www-authenticate", "Bearer")),
        (RateLimited("private-fixture"), 429, ("retry-after", "60")),
        (IdentityError("private-fixture"), 500, ("cache-control", "no-store")),
    ):
        response = await identity_error(request, exc)
        assert response.status_code == code
        assert response.headers[header[0]] == header[1]
        assert b"private-fixture" not in response.body
        assert b"fixture" in response.body
    assert InvalidCredentials in ERROR_MAPPING


@pytest.mark.asyncio
async def test_argon2_service_with_injected_resources() -> None:
    service = create_password_service()
    encoded = await service.hash("fixture-password")
    assert await service.verify("fixture-password", encoded)
    assert not await service.verify("incorrect", encoded)
    assert not await service.verify("fixture-password", None)


@pytest.mark.asyncio
async def test_api_key_lifecycle_and_scopes() -> None:
    users, keys, wallets = AsyncMock(), AsyncMock(), AsyncMock()
    user = UserAccount(id=uuid4(), email="fixture@example.com", role="user", status="active")
    actor = AuthenticatedUser(
        user=user,
        session=SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0),
    )
    users.get.return_value = user
    keys.count_active.return_value = 0
    tx = UnitOfWork(api_keys=keys, users=users, wallets=wallets,
                    subscriptions=AsyncMock(), provider_accounts=AsyncMock(), ledger=AsyncMock(), holds=AsyncMock(),
                                 generation_charges=AsyncMock(), generations=AsyncMock())

    class FakeUow:
        @asynccontextmanager
        async def open(self) -> AsyncIterator[UnitOfWork]:
            yield tx

    uow = cast(UnitOfWorkFactory, FakeUow())
    service = APIKeyService(uow=uow)
    scopes = frozenset({UserScope.BILLING_READ})
    issued = await service.issue(actor=actor, scopes=scopes, expires_in_days=1)
    args = keys.create.await_args.kwargs
    assert args["digest"] == sha256(issued.secret.encode()).digest()
    assert issued.secret not in repr(issued)
    users.get.assert_awaited_once_with(user.id, for_update=True)
    keys.find.return_value = issued.key
    principal = await service.authenticate(issued.secret)
    assert principal.scopes == scopes and principal.api_key_id == issued.key.id
    keys.count_active.return_value = API_KEY_LIMIT
    with pytest.raises(APIKeyLimitReached):
        await service.issue(actor=actor, scopes=scopes, expires_in_days=1)
    keys.revoke.return_value = False
    with pytest.raises(ResourceNotFound):
        await service.revoke(actor=actor, key_id=uuid4())
    keys.find.return_value = None
    with pytest.raises(InvalidSession):
        await service.authenticate(issued.secret)
    wallets.get.return_value = WalletSnapshot(id=uuid4(), user_id=user.id, unit="CREDIT",
                                              balance=WalletBalance(9, 3), version=1)
    assert (await BillingService(uow=uow).balance(user_id=user.id)).balance.reserved == 3
    wallets.get.assert_awaited_once_with(user.id)
