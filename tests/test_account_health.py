from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from ai_api.clients.mock_health import MockAccountProbe
from ai_api.datasources.postgresql import queries
from ai_api.services.account_health import AccountHealthService
from ai_api.types.dataclasses.account_health import HealthObservation
from pydantic import SecretStr


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,retry,expected",
    [
        (401, "", 300),
        (403, "", 300),
        (429, "", 60),
        (429, "1", 30),
        (429, "120", 120),
        (429, "999999", 300),
    ],
)
async def test_http_cooldown(status, retry, expected):
    def handler(request):
        assert request.url.path == "/v1/account"
        return httpx.Response(status, headers={"Retry-After": retry})

    async with httpx.AsyncClient(
        base_url="http://mock.test",
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await MockAccountProbe(client=client).check(
            account_id=uuid4(),
            api_key=SecretStr("fixture"),
        )
    assert not result.available
    assert result.cooldown_seconds == expected


@pytest.mark.asyncio
async def test_successful_observation():
    async with httpx.AsyncClient(
        base_url="http://mock.test",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={"available": True, "balance": 100, "unit": "MOCK_CREDIT"},
            )
        ),
    ) as client:
        result = await MockAccountProbe(client=client).check(
            account_id=uuid4(),
            api_key=SecretStr("fixture"),
        )
    assert result == HealthObservation(available=True, balance=100)


@pytest.mark.asyncio
async def test_failed_probe_records_unavailable_without_claiming_success():
    candidate = SimpleNamespace(
        credential=SimpleNamespace(scope=SimpleNamespace(account_id=uuid4())),
        updated_at=datetime.now(UTC),
    )
    repository = AsyncMock()
    repository.due.return_value = (candidate,)
    repository.record.return_value = False
    cipher = AsyncMock()
    cipher.decrypt.return_value = SimpleNamespace(api_key=SecretStr("fixture"))
    probe = AsyncMock()
    probe.check.side_effect = TimeoutError()
    service = AccountHealthService(repository=repository, probe=probe, cipher=cipher)
    assert await service.run_once() == 0
    repository.record.assert_awaited_once_with(
        candidate=candidate,
        observation=HealthObservation(
            available=False,
            cooldown_seconds=30,
        ),
    )


def test_sql_guards_and_balance_preservation():
    sql = str(queries.MOCK_HEALTH_RECORD)
    assert "a.updated_at = :updated_at" in sql
    assert "a.active_tasks = 0" in sql
    assert "a.reserved_balance = 0" in sql
    assert "ELSE a.balance END" in sql
    assert "c.id = :credential_id" in sql
    assert "GREATEST(a.cooldown_until" in sql
    assert "cooldown_until" in str(queries.MOCK_HEALTH_CANDIDATES)
