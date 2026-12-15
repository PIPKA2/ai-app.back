import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from ai_http.base import BaseHTTPClient
from ai_provider_sdk import control as control_module
from ai_provider_sdk import runtime as runtime_module
from ai_provider_sdk.control import ControlClient
from ai_provider_sdk.errors import ControlUnauthorized, ControlUnavailable, WorkerLeaseLost
from ai_provider_sdk.runtime import WorkerRuntime
from ai_types.dtos.v1.manifest import ProviderManifest
from pydantic import SecretStr


class ControlFixture:
    def __init__(self) -> None:
        self.service_id = uuid4()
        self.bootstrap = "b" * 43
        self.access = "svc_" + "a" * 43
        self.refresh = "svr_" + "r" * 43
        self.calls: list[str] = []
        self.lease: dict | None = None
        self.refresh_count = 0
        self.lose_refresh = False
        self.fail_heartbeat = False
        self.change_version = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rsplit("/", 1)[-1]
        self.calls.append(path)
        body = json.loads(request.content)
        if path == "exchange":
            assert body == {"service_id": str(self.service_id), "bootstrap_secret": self.bootstrap}
            assert "authorization" not in request.headers
            return self.tokens()
        if path == "refresh":
            assert body == {"refresh_token": self.refresh}
            assert "authorization" not in request.headers
            self.refresh_count += 1
            self.access = "svc_" + "x" * 43
            self.refresh = "svr_" + "y" * 43
            if self.lose_refresh:
                raise httpx.ReadTimeout("fixture lost reply", request=request)
            return self.tokens()
        assert request.headers["authorization"] == "Bearer " + self.access
        if path == "register":
            assert body["ready"] is False
            self.lease = {
                "instance_id": body["instance_id"],
                "service_id": str(self.service_id),
                "provider": body["manifest"]["provider"],
                "adapter_version": body["adapter_version"],
                "manifest_version": body["manifest"]["manifest_version"],
                "manifest_digest": "a" * 64,
                "auth_version": 1,
                "ready": False,
                "draining": False,
            }
            return httpx.Response(200, json=self.lease)
        assert self.lease is not None and body["instance_id"] == self.lease["instance_id"]
        if path == "heartbeat":
            if self.fail_heartbeat:
                return httpx.Response(409, json={"error": {"code": "REGISTRY_LEASE_EXPIRED"}})
            self.lease.update(ready=body["ready"], draining=body["draining"])
            if self.change_version:
                self.lease["auth_version"] += 1
            return httpx.Response(200, json=self.lease)
        assert path == "unregister"
        return httpx.Response(204)

    def tokens(self) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "access_token": self.access,
                "refresh_token": self.refresh,
                "token_type": "Bearer",
                "expires_in": 300,
                "refresh_expires_in": 3600,
            },
        )

    def runtime(self, client: httpx.AsyncClient) -> WorkerRuntime:
        control = ControlClient(
            http=BaseHTTPClient(client=client),
            service_id=self.service_id,
            bootstrap_secret=SecretStr(self.bootstrap),
        )
        return WorkerRuntime(
            control=control,
            manifest=ProviderManifest(
                provider="mock", protocol_version=1, manifest_version=1, models=()
            ),
            adapter_version="1.0",
        )


@pytest.mark.asyncio
async def test_start_ready_drain_unregister() -> None:
    fixture = ControlFixture()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fixture.handle), base_url="https://control.test"
    ) as client:
        worker = fixture.runtime(client)
        async with worker.open():
            assert not worker.ready
            with pytest.raises(WorkerLeaseLost):
                worker.require_ready()
            await worker.set_ready(True)
            worker.require_ready()
            await worker.begin_drain()
            assert not worker.ready and worker.lease is not None and worker.lease.draining
            with pytest.raises(WorkerLeaseLost):
                await worker.set_ready(True)
        assert not worker.ready
        with pytest.raises(WorkerLeaseLost):
            async with worker.open():
                pass
    assert fixture.calls == ["exchange", "register", "heartbeat", "heartbeat", "unregister"]


@pytest.mark.asyncio
async def test_refresh_is_rotated_before_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = ControlFixture()
    clock = [100.0]
    monkeypatch.setattr(control_module, "monotonic", lambda: clock[0])
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fixture.handle), base_url="https://control.test"
    ) as client:
        async with fixture.runtime(client).open() as worker:
            clock[0] += 285
            await worker.set_ready(True)
            await worker.set_ready(False)
    assert fixture.refresh_count == 1
    assert fixture.calls == [
        "exchange",
        "register",
        "refresh",
        "heartbeat",
        "heartbeat",
        "unregister",
    ]


@pytest.mark.asyncio
async def test_lost_refresh_reply_never_replayed(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = ControlFixture()
    fixture.lose_refresh = True
    clock = [100.0]
    monkeypatch.setattr(control_module, "monotonic", lambda: clock[0])
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fixture.handle), base_url="https://control.test"
    ) as client:
        async with fixture.runtime(client).open() as worker:
            clock[0] += 285
            with pytest.raises(ControlUnavailable):
                await worker.set_ready(True)
            await worker.wait_lost()
            assert not worker.ready
            with pytest.raises(WorkerLeaseLost):
                await worker.set_ready(True)
    assert fixture.calls == ["exchange", "register", "refresh"]
    assert fixture.refresh_count == 1


@pytest.mark.asyncio
async def test_background_heartbeat_stops_on_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = ControlFixture()
    monkeypatch.setattr(runtime_module, "WORKER_HEARTBEAT_INTERVAL", 0.01)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fixture.handle), base_url="https://control.test"
    ) as client:
        async with fixture.runtime(client).open() as worker:
            await worker.set_ready(True)
            fixture.fail_heartbeat = True
            await asyncio.wait_for(worker.wait_lost(), 1)
            assert not worker.ready
            with pytest.raises(WorkerLeaseLost):
                worker.require_ready()
    assert fixture.calls.count("register") == 1


@pytest.mark.asyncio
async def test_changed_auth_version_fails_closed() -> None:
    fixture = ControlFixture()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fixture.handle), base_url="https://control.test"
    ) as client:
        async with fixture.runtime(client).open() as worker:
            fixture.change_version = True
            with pytest.raises(WorkerLeaseLost):
                await worker.set_ready(True)
            assert not worker.ready


@pytest.mark.asyncio
async def test_local_lease_deadline_is_conservative(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = ControlFixture()
    clock = [100.0]
    monkeypatch.setattr(runtime_module, "monotonic", lambda: clock[0])
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fixture.handle), base_url="https://control.test"
    ) as client:
        async with fixture.runtime(client).open() as worker:
            await worker.set_ready(True)
            clock[0] += 25
            assert not worker.ready
            with pytest.raises(WorkerLeaseLost):
                await worker.set_ready(True)
            await worker.wait_lost()
    assert fixture.calls.count("heartbeat") == 1


@pytest.mark.asyncio
async def test_unauthorized_exchange_never_registers() -> None:
    fixture = ControlFixture()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(401)),
        base_url="https://control.test",
    ) as client:
        worker = fixture.runtime(client)
        with pytest.raises(ControlUnauthorized):
            async with worker.open():
                pass
        assert not worker.ready
