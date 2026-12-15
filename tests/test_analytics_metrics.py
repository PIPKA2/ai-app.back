from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from ai_infra.analytics_metrics import Observation, management_origin, probe, queue_snapshot
from ai_infra.analytics_provision import QUARANTINE
from ai_infra.rabbitmq_topology import ANALYTICS


def test_observed_age_is_not_backlog_or_zero_for_empty_history():
    now = datetime(1970, 1, 1, 0, 0, 10, tzinfo=UTC)
    empty = Observation(
        family="ledger", latest_event_us=None, latest_insert_us=None, max_delay_ms=None
    )
    assert empty.snapshot(now)["observed_event_age_seconds"] is None
    row = Observation(
        family="ledger", latest_event_us=1_000_001,
        latest_insert_us=3_000_001, max_delay_ms=2000,
    )
    result = row.snapshot(now)
    assert result["observed_event_age_seconds"] == 8.999999
    assert result["max_observed_delay_ms"] == 2000
    assert result["latest_event_at"] == "1970-01-01T00:00:01.000001+00:00"


@pytest.mark.parametrize("url", [
    "https://user:password@example.invalid", "http://localhost/path",
    "https://localhost?secret=1", "file:///tmp/x",
])
def test_management_origin_rejects_credentials_and_untrusted_paths(url):
    with pytest.raises(ValueError):
        management_origin(url)


@pytest.mark.asyncio
async def test_probe_failure_is_not_zero_and_hides_details():
    broken = AsyncMock(side_effect=RuntimeError("secret"))
    assert await probe(broken()) == {"ok": False, "data": None}


@pytest.mark.asyncio
async def test_queue_metrics_are_read_only_and_require_both_counts():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={
            "messages_ready": 5, "messages_unacknowledged": 2, "secret": "ignored"
        })

    async with httpx.AsyncClient(
        base_url="http://fixture", transport=httpx.MockTransport(handler)
    ) as client:
        result = await queue_snapshot(client, vhost="/")
    assert set(result) == {ANALYTICS, QUARANTINE}
    assert result[ANALYTICS] == {"messages_ready": 5, "messages_unacknowledged": 2}
    assert all(r.method == "GET" and "%2F" in r.url.raw_path.decode() for r in requests)

    async with httpx.AsyncClient(
        base_url="http://fixture",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"messages_ready": 0})),
    ) as client:
        assert (await probe(queue_snapshot(client, vhost="/")))["ok"] is False
