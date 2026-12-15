from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from ai_api.app import create_control, create_gateway
from ai_api.dependencies.security import get_identity_service
from ai_api.errors.analytics import AnalyticsUnavailable
from ai_api.routes.analytics_admin.dependencies import get_analytics_service
from ai_api.services.analytics import AnalyticsService
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity


def actor(role):
    user = UserAccount(id=uuid4(), email="fixture@example.invalid", role=role, status="active")
    return AuthenticatedUser(
        user=user, session=SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0)
    )


@pytest.fixture
def window():
    end = datetime.now(UTC) - timedelta(minutes=1)
    return {"start": (end - timedelta(days=1)).isoformat(), "end": end.isoformat()}


@pytest.fixture
def configured():
    app = create_gateway()
    identity, reader = AsyncMock(), AsyncMock()
    identity.authenticate.return_value = actor("admin")
    app.dependency_overrides[get_identity_service] = lambda: identity
    app.dependency_overrides[get_analytics_service] = lambda: AnalyticsService(reader=reader)
    return app, identity, reader


@pytest.mark.asyncio
async def test_admin_reports_auth_bounds_and_precision(configured, window):
    app, identity, reader = configured
    reader.read.return_value = [
        {"unit": "CREDIT", "entry_type": "capture", "entries": 1,
         "available_delta": "0", "reserved_delta": "-9223372036854775809"}
    ]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        path = "/admin/v1/analytics/billing"
        assert (await client.get(path, params=window)).status_code == 401
        denied = await client.get(
            path, params=window, headers={"Authorization": "Bearer aik_fixture"}
        )
        assert denied.status_code == 403
        identity.authenticate.return_value = actor("user")
        headers = {"Authorization": "Bearer fixture"}
        assert (await client.get(path, params=window, headers=headers)).status_code == 403
        reader.read.assert_not_awaited()
        identity.authenticate.return_value = actor("admin")
        for params in (
            {**window, "limit": 1001},
            {**window, "start": window["end"]},
            {**window, "start": "2020-01-01T00:00:00"},
        ):
            assert (await client.get(path, params=params, headers=headers)).status_code == 422
        reader.read.assert_not_awaited()
        result = await client.get(path, params={**window, "limit": 1}, headers=headers)
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        assert result.json()["items"][0]["reserved_delta"] == "-9223372036854775809"
        assert reader.read.await_args.kwargs["limit"] == 2


@pytest.mark.asyncio
async def test_analytics_outage_and_oversized_report(configured, window):
    app, _, reader = configured
    headers = {"Authorization": "Bearer fixture"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        path = "/admin/v1/analytics/generations"
        reader.read.return_value = [
            {"status": "completed", "generations": 1},
            {"status": "failed", "generations": 1},
        ]
        result = await client.get(path, params={**window, "limit": 1}, headers=headers)
        assert result.status_code == 422
        assert result.json()["error"]["code"] == "ANALYTICS_REPORT_TOO_LARGE"
        reader.read.side_effect = AnalyticsUnavailable("fixture-secret")
        result = await client.get(path, params=window, headers=headers)
        assert result.status_code == 503
        assert "fixture-secret" not in result.text
        assert result.headers["cache-control"] == "no-store"
        app.dependency_overrides[get_analytics_service] = lambda: AnalyticsService(reader=None)
        assert (await client.get(path, params=window, headers=headers)).status_code == 503


def test_analytics_routes_only_on_gateway():
    paths = create_gateway().openapi()["paths"]
    assert "/admin/v1/analytics/generations" in paths
    assert "/admin/v1/analytics/provider-health" in paths
    assert "/admin/v1/analytics/terminal-performance" in paths
    assert not any(
        path.startswith("/admin/v1/analytics") for path in create_control().openapi()["paths"]
    )


@pytest.mark.asyncio
async def test_provider_report_http_preserves_nulls_and_exact_timestamps(configured, window):
    app, _, reader = configured
    provider, account = uuid4(), uuid4()
    headers = {"Authorization": "Bearer fixture"}
    observed = datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=UTC)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    elapsed = observed - epoch
    micros = (elapsed.days * 86400 + elapsed.seconds) * 1_000_000 + elapsed.microseconds
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        reader.read.return_value = [{
            "provider_id": provider,
            "account_id": account,
            "available": False,
            "balance": None,
            "unit": None,
            "cooldown_until": micros + 60_000_000,
            "observed_at": micros,
        }]
        result = await client.get(
            "/admin/v1/analytics/provider-health", params=window, headers=headers
        )
        assert result.status_code == 200
        item = result.json()["items"][0]
        assert item["balance"] is None and item["unit"] is None
        assert datetime.fromisoformat(item["observed_at"]) == observed
        assert datetime.fromisoformat(item["cooldown_until"]) == observed + timedelta(seconds=60)

        reader.read.return_value = [{
            "provider_id": provider,
            "unit": "VENDOR",
            "cost_kind": "estimate",
            "entries": 1,
            "total": "0.00000001",
        }]
        result = await client.get(
            "/admin/v1/analytics/provider-costs", params=window, headers=headers
        )
        assert result.status_code == 200
        assert Decimal(result.json()["items"][0]["total"]) == Decimal("0.00000001")


@pytest.mark.asyncio
async def test_freshness_http_distinguishes_empty_projection(configured, window):
    app, _, reader = configured
    reader.read.return_value = [{
        "family": "ledger",
        "latest_event_at": None,
        "latest_insert_at": None,
        "max_observed_delay_ms": None,
    }]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        result = await client.get(
            "/admin/v1/analytics/freshness", params=window,
            headers={"Authorization": "Bearer fixture"},
        )
    assert result.status_code == 200
    data = result.json()
    assert data["consistency"] == "eventual"
    assert datetime.fromisoformat(data["as_of"]).utcoffset() == timedelta(0)
    assert data["items"][0]["max_observed_delay_ms"] is None
    assert data["items"][0]["latest_event_at"] is None
