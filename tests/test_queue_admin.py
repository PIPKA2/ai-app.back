import httpx
import pytest
from ai_api.datasources.rabbitmq.repositories.queues import QueueRepository
from ai_api.errors.support_admin import SupportReadUnavailable
from anyio import CapacityLimiter


@pytest.mark.asyncio
async def test_queue_repository_reads_only_exact_metadata():
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("mock.v1.dead"):
            return httpx.Response(404)
        return httpx.Response(200, json={
            "messages_ready": 3, "messages_unacknowledged": 1, "payload": "not returned"
        })

    async with httpx.AsyncClient(
        base_url="https://fixture.invalid", transport=httpx.MockTransport(handler)
    ) as client:
        repo = QueueRepository(client=client, vhost="/", limiter=CapacityLimiter(1))
        rows = await repo.observed(provider="mock")
    assert len(rows) == 4
    assert rows[0].messages_ready == 3
    assert rows[-1].provisioned is False
    assert rows[-1].messages_ready is None
    assert all(request.method == "GET" for request in requests)
    assert all(b"%2F" in request.url.raw_path for request in requests)
    assert "payload" not in rows[0].model_dump()


@pytest.mark.asyncio
async def test_missing_queue_statistics_are_not_zero():
    async with httpx.AsyncClient(
        base_url="https://fixture.invalid",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"messages_ready": 0})),
    ) as client:
        repo = QueueRepository(client=client, vhost="/", limiter=CapacityLimiter(1))
        with pytest.raises(SupportReadUnavailable):
            await repo.observed(provider=None)
