from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.submit_receipts import PostgreSQLSubmitReceipts
from ai_api.errors.attempt_claims import SubmitReceiptDenied
from ai_api.services.attempt_claims import SubmitReceiptService
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_provider_sdk.errors import ControlUnavailable, ProviderOutcomeUnknown, WorkerLeaseLost
from ai_provider_sdk.submit import SubmitExecutor
from ai_provider_sdk.types.dtos import SubmitResult
from ai_types.dtos.v1.attempts import (
    SubmitCredentialResponse,
    SubmitIntentResponse,
    SubmitReceiptRequest,
    SubmitReceiptResponse,
)
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from ai_types.dtos.v1.registry import InstanceLease
from pydantic import SecretStr


@pytest.fixture
def binding():
    identity = ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider="mock", auth_version=1)
    lease = InstanceLease(
        instance_id=uuid4(),
        service_id=identity.id,
        provider="mock",
        adapter_version="1.0",
        manifest_version=2,
        manifest_digest="a" * 64,
        ready=True,
        auth_version=1,
    )
    receipt = SubmitReceiptRequest(
        generation_id=uuid4(),
        attempt_id=uuid4(),
        instance_id=lease.instance_id,
        fence=1,
        external_task_id="fixture-task",
    )
    command = SubmitCommand(
        schema_version=1,
        message_id=uuid4(),
        type="attempt.submit",
        occurred_at=datetime.now(UTC),
        correlation_id=receipt.generation_id,
        generation_id=receipt.generation_id,
        attempt_id=receipt.attempt_id,
        provider="mock",
        account_id=uuid4(),
        fence=1,
        payload=SubmitPayload(
            operation="text-to-video", external_model_id="fixture", payload={"prompt": "fixture"}
        ),
    )
    return identity, lease, receipt, command


class Sessions:
    def __init__(self, receipt):
        self.calls = []
        self.values = {
            queries.RECEIPT_LOCK_GENERATION: {"status": "submitting", "state_version": 2},
            queries.RECEIPT_LOCK_ATTEMPT: {"status": "submitting", "external_task_id": None},
            queries.RECEIPT_UPDATE_ATTEMPT: receipt.attempt_id,
            queries.RECEIPT_UPDATE_GENERATION: 3,
            queries.INTENT_EVENT: None,
            queries.DISPATCH_OUTBOX: None,
        }

    async def execute(self, statement, params):
        self.calls.append((statement, params.copy()))
        result = MagicMock()
        result.mappings.return_value.one_or_none.return_value = self.values[statement]
        result.scalar_one_or_none.return_value = self.values[statement]
        return result

    @asynccontextmanager
    async def transaction(self):
        try:
            yield self
        except BaseException:
            self.calls.append(("rollback", {}))
            raise
        else:
            self.calls.append(("commit", {}))


@pytest.mark.asyncio
async def test_receipt_records_task_and_event_atomically(binding):
    identity, lease, receipt, _ = binding
    sessions = Sessions(receipt)
    assert await PostgreSQLSubmitReceipts(sessions=sessions).record(
        identity=identity, lease=lease, request=receipt
    )
    assert [x[0] for x in sessions.calls] == [
        queries.RECEIPT_LOCK_GENERATION,
        queries.RECEIPT_LOCK_ATTEMPT,
        queries.RECEIPT_UPDATE_ATTEMPT,
        queries.RECEIPT_UPDATE_GENERATION,
        queries.INTENT_EVENT,
        queries.DISPATCH_OUTBOX,
        "commit",
    ]
    assert sessions.calls[2][1]["external_task_id"] == receipt.external_task_id
    assert sessions.calls[-2][1]["payload"]["status"] == "processing"
    assert "external_task_id" not in sessions.calls[-2][1]["payload"]
    from ai_api.services.outbox import OutboxRelay
    from ai_api.types.dataclasses.outbox import OutboxLease

    data = sessions.calls[-2][1]
    assert OutboxRelay._body(
        OutboxLease(
            id=data["id"],
            aggregate_id=receipt.generation_id,
            event_type=data["event_type"],
            exchange_name=data["exchange"],
            routing_key=data["routing_key"],
            payload=data["payload"],
            lease_token=uuid4(),
            publish_attempts=1,
            created_at=datetime.now(UTC),
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("same", [True, False])
async def test_receipt_replay_is_read_only_and_conflicts_are_denied(binding, same):
    identity, lease, receipt, _ = binding
    sessions = Sessions(receipt)
    sessions.values[queries.RECEIPT_LOCK_GENERATION]["status"] = "processing"
    sessions.values[queries.RECEIPT_LOCK_ATTEMPT] = {
        "status": "processing",
        "external_task_id": receipt.external_task_id if same else "other-task",
    }
    repo = PostgreSQLSubmitReceipts(sessions=sessions)
    if same:
        assert not await repo.record(identity=identity, lease=lease, request=receipt)
    else:
        with pytest.raises(SubmitReceiptDenied):
            await repo.record(identity=identity, lease=lease, request=receipt)
    assert len(sessions.calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "statement",
    [
        queries.RECEIPT_LOCK_GENERATION,
        queries.RECEIPT_LOCK_ATTEMPT,
        queries.RECEIPT_UPDATE_ATTEMPT,
        queries.RECEIPT_UPDATE_GENERATION,
    ],
)
async def test_receipt_conflict_rolls_back(binding, statement):
    identity, lease, receipt, _ = binding
    sessions = Sessions(receipt)
    sessions.values[statement] = None
    with pytest.raises(SubmitReceiptDenied):
        await PostgreSQLSubmitReceipts(sessions=sessions).record(
            identity=identity, lease=lease, request=receipt
        )
    assert sessions.calls[-1][0] == "rollback"
    assert queries.DISPATCH_OUTBOX not in [x[0] for x in sessions.calls]


@pytest.mark.asyncio
async def test_receipt_requires_live_binding_but_allows_draining(binding):
    identity, lease, receipt, _ = binding
    repository, leases = AsyncMock(), AsyncMock()
    repository.record.return_value = True
    service = SubmitReceiptService(repository=repository, leases=leases)
    leases.get_live.return_value = lease.model_copy(update={"auth_version": 2})
    with pytest.raises(SubmitReceiptDenied):
        await service.record(identity=identity, request=receipt)
    repository.record.assert_not_awaited()
    leases.get_live.return_value = lease.model_copy(update={"ready": False, "draining": True})
    assert (await service.record(identity=identity, request=receipt)).recorded


def executor(binding):
    _, lease, receipt, command = binding
    control, adapter = AsyncMock(), AsyncMock()
    runtime = SimpleNamespace(lease=lease, require_ready=MagicMock())
    control.begin_submit.return_value = SubmitIntentResponse(external_idempotency_key="fixture-key")
    control.submit_credentials.return_value = SubmitCredentialResponse(
        account_id=command.account_id, credential_version=1, api_key=SecretStr("fixture-secret")
    )
    control.record_submission.return_value = SubmitReceiptResponse(recorded=True)
    adapter.submit.return_value = SubmitResult(
        external_task_id=receipt.external_task_id, state="processing"
    )
    return (
        SubmitExecutor(runtime=runtime, control=control, adapter=adapter),
        control,
        adapter,
        runtime,
    )


@pytest.mark.asyncio
async def test_executor_retries_only_the_receipt(binding):
    _, lease, receipt, command = binding
    service, control, adapter, runtime = executor(binding)
    control.record_submission.side_effect = [
        ControlUnavailable(),
        SubmitReceiptResponse(recorded=False),
    ]
    assert (
        await service.execute(command=command, instance_id=lease.instance_id)
    ).external_task_id == receipt.external_task_id
    adapter.submit.assert_awaited_once()
    assert control.record_submission.await_count == 2
    assert (
        control.record_submission.await_args_list[0] == control.record_submission.await_args_list[1]
    )
    assert adapter.submit.await_args.args[-1] == "fixture-key"
    assert "fixture-secret" not in repr(adapter.submit.await_args)
    assert runtime.require_ready.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["intent", "credential", "account", "lease", "upstream"])
async def test_executor_never_replays_ambiguous_mutation(binding, stage):
    _, lease, _, command = binding
    service, control, adapter, runtime = executor(binding)
    expected = ControlUnavailable
    if stage == "intent":
        control.begin_submit.side_effect = ControlUnavailable()
    elif stage == "credential":
        control.submit_credentials.side_effect = ControlUnavailable()
    elif stage == "account":
        control.submit_credentials.return_value = (
            control.submit_credentials.return_value.model_copy(update={"account_id": uuid4()})
        )
    elif stage == "lease":
        expected = WorkerLeaseLost
        runtime.require_ready.side_effect = [None, WorkerLeaseLost()]
    else:
        expected = ProviderOutcomeUnknown
        adapter.submit.side_effect = TimeoutError()
    with pytest.raises(expected):
        await service.execute(command=command, instance_id=lease.instance_id)
    assert adapter.submit.await_count == (1 if stage == "upstream" else 0)
    control.record_submission.assert_not_awaited()


@pytest.mark.asyncio
async def test_sdk_http_to_control_and_mock_provider(binding, tmp_path):
    import httpx
    from ai_api.routes.attempts.dependencies import (
        get_credential_broker,
        get_intent_service,
        get_receipt_service,
    )
    from ai_api.routes.attempts.router import router
    from ai_api.routes.service_auth.dependencies import get_service_identity
    from ai_api.types.dataclasses.credential_broker import CredentialGrant
    from ai_api.types.dataclasses.credentials import ProviderSecrets
    from ai_http.base import BaseHTTPClient
    from ai_provider_sdk.client import BaseProviderClient
    from ai_provider_sdk.control import ControlClient
    from fastapi import FastAPI
    from mock_upstream.adapter import MockAdapter
    from mock_upstream.app import create_app

    identity, lease, receipt, command = binding
    command = command.model_copy(
        update={
            "payload": SubmitPayload(
                operation="text-to-image",
                external_model_id="mock-text-to-image",
                payload={"prompt": "fixture"},
            )
        }
    )
    app = FastAPI()
    app.include_router(router)
    intents, broker = AsyncMock(), AsyncMock()
    intents.begin.return_value = SubmitIntentResponse(external_idempotency_key="fixture-key")
    broker.issue.return_value = CredentialGrant(
        account_id=command.account_id,
        credential_version=1,
        secrets=ProviderSecrets(api_key=SecretStr("fixture-only")),
    )
    sessions = Sessions(receipt)
    leases = AsyncMock()
    leases.get_live.return_value = lease
    receipts = SubmitReceiptService(
        repository=PostgreSQLSubmitReceipts(sessions=sessions), leases=leases
    )
    app.dependency_overrides.update(
        {
            get_service_identity: lambda: identity,
            get_intent_service: lambda: intents,
            get_receipt_service: lambda: receipts,
            get_credential_broker: lambda: broker,
        }
    )

    @app.post("/internal/v1/auth/exchange")
    async def exchange():
        return {
            "access_token": "svc_" + "a" * 43,
            "refresh_token": "svr_" + "b" * 43,
            "expires_in": 300,
            "refresh_expires_in": 3600,
            "token_type": "Bearer",
        }

    upstream = create_app(store_path=tmp_path / "jobs.sqlite3", test_key="fixture-only")
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://control.test"
        ) as control_http,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=upstream), base_url="https://mock.test"
        ) as upstream_http,
    ):
        client = ControlClient(
            http=BaseHTTPClient(client=control_http),
            service_id=identity.id,
            bootstrap_secret=SecretStr("fixture-bootstrap"),
        )
        await client.authenticate()
        runtime = SimpleNamespace(lease=lease, require_ready=MagicMock())
        adapter = MockAdapter(client=BaseProviderClient(http=BaseHTTPClient(client=upstream_http)))
        result = await SubmitExecutor(runtime=runtime, control=client, adapter=adapter).execute(
            command=command, instance_id=lease.instance_id
        )
        assert sessions.calls[2][1]["external_task_id"] == result.external_task_id
        assert sessions.calls[-1][0] == "commit"
        # Actual grant response, not a masked placeholder, was accepted by MockAdapter.
        response = await control_http.post(
            "/internal/v1/attempts/submit-credentials",
            json={
                "attempt_id": str(receipt.attempt_id),
                "instance_id": str(lease.instance_id),
                "fence": 1,
            },
        )
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json()["api_key"] == "fixture-only"
        assert set(response.json()) == {"account_id", "credential_version", "api_key"}
        assert "fixture-only" not in repr(SubmitCredentialResponse.model_validate(response.json()))
