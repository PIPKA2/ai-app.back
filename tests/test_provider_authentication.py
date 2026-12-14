from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import SecretStr

from ai_api.errors.security import CredentialError
from ai_api.services.provider_authentication import ProviderAuthenticationManager
from ai_api.types.dataclasses.provider_sessions import (
    IssuedTokenPair, ProviderSessionScope, RefreshGrant,
)
from ai_api.types.enums.providers import ProviderAuthType


def fixture():
    scope = ProviderSessionScope(provider_id=uuid4(), account_id=uuid4(),
                                 credential_version=1)
    sessions, authorizer, strategy = AsyncMock(), AsyncMock(), AsyncMock()
    authorizer.authorize.return_value = True
    sessions.get_access.return_value = None
    sessions.take_refresh.return_value = RefreshGrant(owner="fixture", token=SecretStr("old"))
    sessions.commit_refresh.return_value = True
    strategy.refresh.return_value = IssuedTokenPair(
        access=SecretStr("access"), refresh=SecretStr("refresh"),
        access_ttl=60, refresh_ttl=120,
    )
    manager = ProviderAuthenticationManager(
        sessions=sessions, authorizer=authorizer,
        strategies={ProviderAuthType.PASSWORD: strategy},
    )
    return scope, sessions, authorizer, strategy, manager


@pytest.mark.asyncio
async def test_cache_hit_does_not_refresh():
    scope, sessions, _, strategy, manager = fixture()
    sessions.get_access.return_value = SecretStr("cached")
    assert (await manager.access(scope=scope, auth_type=ProviderAuthType.PASSWORD)).get_secret_value() == "cached"
    strategy.refresh.assert_not_awaited()


@pytest.mark.asyncio
async def test_refresh_commits_once_with_reduced_ttl():
    scope, sessions, _, strategy, manager = fixture()
    assert (await manager.access(scope=scope, auth_type=ProviderAuthType.PASSWORD)).get_secret_value() == "access"
    strategy.refresh.assert_awaited_once()
    sessions.commit_refresh.assert_awaited_once()
    assert 0 < sessions.commit_refresh.await_args.kwargs["access_ttl"] < 60


@pytest.mark.asyncio
async def test_ambiguous_refresh_is_not_retried():
    scope, sessions, _, strategy, manager = fixture()
    strategy.refresh.side_effect = TimeoutError("private")
    with pytest.raises(CredentialError, match="Provider session unavailable"):
        await manager.access(scope=scope, auth_type=ProviderAuthType.PASSWORD)
    strategy.refresh.assert_awaited_once()
    sessions.commit_refresh.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_grant_no_upstream_call():
    scope, sessions, _, strategy, manager = fixture()
    sessions.take_refresh.return_value = None
    with pytest.raises(CredentialError):
        await manager.access(scope=scope, auth_type=ProviderAuthType.PASSWORD)
    strategy.refresh.assert_not_awaited()


@pytest.mark.asyncio
async def test_revoked_scope_before_commit():
    scope, sessions, authorizer, strategy, manager = fixture()
    authorizer.authorize.side_effect = [True, True, False]
    with pytest.raises(CredentialError):
        await manager.access(scope=scope, auth_type=ProviderAuthType.PASSWORD)
    strategy.refresh.assert_awaited_once()
    sessions.commit_refresh.assert_not_awaited()
