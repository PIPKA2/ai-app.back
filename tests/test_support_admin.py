from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from ai_api.app import create_gateway
from ai_api.dependencies.security import get_identity_service
from ai_api.routes.support_admin.dependencies import get_support_service
from ai_api.services.support_admin import SupportService
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity


def actor(role):
    user = UserAccount(id=uuid4(), email="fixture@example.invalid", role=role, status="active")
    return AuthenticatedUser(
        user=user, session=SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0)
    )


@pytest.mark.asyncio
async def test_support_role_and_admin_wallet_boundary():
    app = create_gateway()
    identity, reader = AsyncMock(), AsyncMock()
    app.dependency_overrides[get_identity_service] = lambda: identity
    app.dependency_overrides[get_support_service] = lambda: SupportService(reader=reader)
    identity.authenticate.return_value = actor("support")
    now, uid = datetime.now(UTC), uuid4()
    rows = [{
        "id": uuid4(), "user_id": uid, "model_id": uuid4(), "operation": "text-to-image",
        "requested_provider_id": None, "quoted_price": 30, "status": "queued",
        "created_at": now, "deadline_at": now, "state_version": 0,
        "request_payload": {"prompt": "secret-fixture"},
    } for _ in range(2)]
    reader.generations.return_value = rows
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        headers={"Authorization": "Bearer fixture"},
    ) as client:
        result = await client.get("/admin/v1/generations", params={"limit": 1})
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        assert "secret-fixture" not in result.text
        assert result.json()["next_cursor"]["id"] == str(rows[0]["id"])
        assert (await client.get("/admin/v1/users")).status_code == 403
        assert (await client.get(f"/admin/v1/users/{uid}/wallet")).status_code == 403
        reader.users.assert_not_awaited()
        reader.wallet.assert_not_awaited()
        identity.authenticate.return_value = actor("user")
        assert (await client.get("/admin/v1/generations")).status_code == 403
        identity.authenticate.return_value = actor("admin")
        reader.users.return_value = []
        assert (await client.get("/admin/v1/users")).status_code == 200
        reader.wallet.return_value = None
        assert (await client.get(f"/admin/v1/users/{uid}/wallet")).status_code == 404
        invalid = await client.get("/admin/v1/generations", params={"before_id": str(uid)})
        assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_admin_wallet_only_returns_allowlisted_ledger():
    app = create_gateway()
    identity, reader = AsyncMock(), AsyncMock()
    identity.authenticate.return_value = actor("admin")
    app.dependency_overrides[get_identity_service] = lambda: identity
    app.dependency_overrides[get_support_service] = lambda: SupportService(reader=reader)
    uid, wid = uuid4(), uuid4()
    reader.wallet.return_value = (
        {"id": wid, "user_id": uid, "unit": "CREDIT", "available_balance": 70,
         "reserved_balance": 30, "version": 1},
        [{"id": uuid4(), "entry_type": "hold", "delta_available": -30, "delta_reserved": 30,
          "available_after": 70, "reserved_after": 30, "generation_id": uuid4(),
          "actor_id": None, "created_at": datetime.now(UTC), "reason": "secret-fixture"}],
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        headers={"Authorization": "Bearer fixture"},
    ) as client:
        result = await client.get(f"/admin/v1/users/{uid}/wallet")
    assert result.status_code == 200
    assert result.json()["available_balance"] == 70
    assert result.json()["ledger"]["items"][0]["delta_reserved"] == 30
    assert "secret-fixture" not in result.text
