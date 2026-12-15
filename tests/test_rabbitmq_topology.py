import re

import httpx
import pytest
from ai_infra.rabbitmq_topology import create_missing_runtime_users, provision, topology


def test_provider_queue_and_dead_letter_binding():
    operations = topology("pixverse", "/", "relay", "pixverse-worker")
    queue = "generation.pixverse.v1"
    payload = next(
        body
        for method, path, body in operations
        if method == "PUT" and path == f"/api/queues/%2F/{queue}"
    )
    assert payload["arguments"]["x-delivery-limit"] == 5
    assert payload["arguments"]["x-queue-type"] == "quorum"
    assert payload["arguments"]["x-dead-letter-routing-key"] == queue
    assert all(method in ("PUT", "POST") for method, _, _ in operations)


def test_permissions_are_provider_scoped():
    operations = topology("mock", "/", "relay", "mock-worker")
    worker = operations[-1][2]
    publisher = operations[-2][2]
    assert re.fullmatch(worker["read"], "generation.mock.v1")
    assert not re.fullmatch(worker["read"], "generation.pika.v1")
    assert not re.fullmatch(worker["configure"], "generation.mock.v1")
    assert not re.fullmatch(worker["write"], "")
    assert re.fullmatch(publisher["write"], "generation.commands.v1")
    assert not re.fullmatch(publisher["write"], "generationXcommandsXv1")


@pytest.mark.parametrize("provider", ["analytics", "../mock", "", "UPPER"])
def test_invalid_provider(provider):
    with pytest.raises(ValueError):
        topology(provider, "/", "relay", "worker")


def test_admin_runtime_identity_rejected_before_request():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected network call")),
        base_url="http://rabbitmq",
    ) as client:
        with pytest.raises(ValueError):
            provision(
                client,
                provider="mock",
                vhost="/",
                publisher="admin",
                worker="worker",
                administrator="admin",
            )


def test_tagged_runtime_user_rejected_before_writes():
    def handler(request):
        assert request.method == "GET"
        return httpx.Response(200, json={"tags": ["administrator"]})

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://rabbitmq") as client:
        with pytest.raises(ValueError):
            provision(
                client,
                provider="mock",
                vhost="/",
                publisher="relay",
                worker="worker",
                administrator="admin",
            )


def test_conflicting_topology_stops_without_delete():
    calls = []

    def handler(request):
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json={"tags": []})
        return httpx.Response(400)

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://rabbitmq") as client:
        with pytest.raises(httpx.HTTPStatusError):
            provision(
                client,
                provider="mock",
                vhost="/",
                publisher="relay",
                worker="worker",
                administrator="admin",
            )
    assert calls == ["GET", "GET", "PUT"]


def test_create_fresh_runtime_users():
    import json

    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(404)
        payload = json.loads(request.content)
        assert payload["tags"] == ""
        assert len(payload["password"]) >= 32
        return httpx.Response(201)

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://rabbitmq") as client:
        create_missing_runtime_users(
            client,
            administrator="admin",
            publisher="relay",
            worker="worker",
            publisher_password="a" * 32,
            worker_password="b" * 32,
        )
    assert calls == [
        ("GET", "/api/users/relay"),
        ("PUT", "/api/users/relay"),
        ("GET", "/api/users/worker"),
        ("PUT", "/api/users/worker"),
    ]


def test_existing_runtime_user_is_not_overwritten():
    def handler(request):
        assert request.method == "GET"
        return httpx.Response(200, json={"tags": []})

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://rabbitmq") as client:
        with pytest.raises(ValueError):
            create_missing_runtime_users(
                client,
                administrator="admin",
                publisher="relay",
                worker="worker",
                publisher_password="a" * 32,
                worker_password="b" * 32,
            )
