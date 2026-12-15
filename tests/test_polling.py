from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.polling import PostgreSQLPolling
from ai_api.errors.attempt_claims import PollClaimDenied, PollReceiptDenied
from ai_api.services.polling import PollService
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_provider_sdk.errors import ControlUnavailable, WorkerLeaseLost
from ai_provider_sdk.polling import PollExecutor
from ai_provider_sdk.types.dtos import PollResult
from ai_types.dtos.v1.attempts import SubmitCredentialResponse
from ai_types.dtos.v1.polling import (
    PollClaim,
    PollClaimRequest,
    PollClaimResponse,
    PollReceiptRequest,
    PollReceiptResponse,
)
from ai_types.dtos.v1.registry import InstanceLease
from ai_types.enums.polling import PollState
from pydantic import SecretStr, ValidationError
from sqlalchemy.dialects.postgresql import dialect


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
    claim = PollClaim(
        generation_id=uuid4(),
        attempt_id=uuid4(),
        instance_id=lease.instance_id,
        fence=2,
        account_id=uuid4(),
        external_task_id="fixture-task",
    )
    return identity, lease, claim


def receipt(claim, state=PollState.PROCESSING):
    return PollReceiptRequest(
        generation_id=claim.generation_id,
        attempt_id=claim.attempt_id,
        instance_id=claim.instance_id,
        fence=claim.fence,
        state=state,
        result_count=1 if state == PollState.SUCCEEDED else 0,
    )


class Sessions:
    def __init__(self, claim):
        self.calls = []
        self.values = {
            queries.POLL_LOCK_GENERATION: claim.generation_id,
            queries.POLL_LOCK_ATTEMPT: claim.attempt_id,
            queries.POLL_BIND_ATTEMPT: claim.model_dump(exclude={"instance_id"}),
            queries.POLL_REPORT_LOCK_GENERATION: {"status": "processing", "state_version": 3},
            queries.POLL_REPORT_LOCK_ATTEMPT: "processing",
            queries.POLL_FIND_OBSERVATION: None,
            queries.POLL_FINISH_ATTEMPT: claim.attempt_id,
            queries.POLL_INSERT_OBSERVATION: None,
            queries.POLL_FINISH_GENERATION: 4,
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
async def test_claim_locks_generation_then_attempt(binding):
    identity, lease, claim = binding
    sessions = Sessions(claim)
    result = await PostgreSQLPolling(sessions=sessions).claim(identity=identity, lease=lease)
    assert result == claim
    assert [x[0] for x in sessions.calls] == [
        queries.POLL_LOCK_GENERATION,
        queries.POLL_LOCK_ATTEMPT,
        queries.POLL_BIND_ATTEMPT,
        "commit",
    ]
    assert sessions.calls[2][1]["lease_seconds"] == 30
    assert sessions.calls[2][1]["auth_version"] == identity.auth_version


@pytest.mark.asyncio
async def test_no_due_task_returns_empty_claim(binding):
    identity, lease, claim = binding
    sessions = Sessions(claim)
    sessions.values[queries.POLL_LOCK_GENERATION] = None
    assert await PostgreSQLPolling(sessions=sessions).claim(identity=identity, lease=lease) is None
    assert len(sessions.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "state,expected_attempt,expected_generation",
    [
        (PollState.PROCESSING, "processing", "processing"),
        (PollState.SUCCEEDED, "uploading", "uploading"),
        (PollState.FAILED, "unknown", "needs_reconciliation"),
        (PollState.CANCELLED, "unknown", "needs_reconciliation"),
        (PollState.UNKNOWN, "unknown", "needs_reconciliation"),
    ],
)
async def test_receipt_transitions_preserve_reserves(
    binding, state, expected_attempt, expected_generation
):
    identity, lease, claim = binding
    sessions = Sessions(claim)
    result = await PostgreSQLPolling(sessions=sessions).record(
        identity=identity, lease=lease, request=receipt(claim, state)
    )
    assert result
    assert sessions.calls[-1][0] == "commit"
    statements = [x[0] for x in sessions.calls]
    params = sessions.calls[3][1]
    assert params["attempt_status"] == expected_attempt
    assert params["generation_status"] == expected_generation
    assert params["poll_seconds"] == 10
    assert queries.POLL_INSERT_OBSERVATION in statements
    assert all("wallet_" not in str(x) and "account_reservations" not in str(x) for x in statements)
    if state == PollState.PROCESSING:
        assert queries.POLL_FINISH_GENERATION not in statements
        assert queries.DISPATCH_OUTBOX not in statements
    else:
        from ai_api.services.outbox import OutboxRelay
        from ai_api.types.dataclasses.outbox import OutboxLease

        data = sessions.calls[-2][1]
        assert data["payload"]["status"] == expected_generation
        assert OutboxRelay._body(
            OutboxLease(
                id=data["id"],
                aggregate_id=claim.generation_id,
                event_type=data["event_type"],
                exchange_name=data["exchange"],
                routing_key=data["routing_key"],
                payload=data["payload"],
                lease_token=uuid4(),
                publish_attempts=1,
                created_at=datetime.now(UTC),
            )
        )
        assert "external_task_id" not in data["payload"]


@pytest.mark.asyncio
@pytest.mark.parametrize("same", [True, False])
async def test_repeated_receipt_is_read_only_or_conflict(binding, same):
    identity, lease, claim = binding
    sessions = Sessions(claim)
    sessions.values[queries.POLL_FIND_OBSERVATION] = {
        "state": "succeeded" if same else "failed",
        "result_count": 1 if same else 0,
    }
    sessions.values[queries.POLL_REPORT_LOCK_GENERATION]["status"] = "uploading"
    sessions.values[queries.POLL_REPORT_LOCK_ATTEMPT] = "uploading"
    repo = PostgreSQLPolling(sessions=sessions)
    if same:
        assert not await repo.record(
            identity=identity, lease=lease, request=receipt(claim, PollState.SUCCEEDED)
        )
    else:
        with pytest.raises(PollReceiptDenied):
            await repo.record(
                identity=identity, lease=lease, request=receipt(claim, PollState.SUCCEEDED)
            )
    assert queries.POLL_FINISH_ATTEMPT not in [x[0] for x in sessions.calls]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "statement",
    [queries.POLL_REPORT_LOCK_ATTEMPT, queries.POLL_FINISH_ATTEMPT, queries.POLL_FINISH_GENERATION],
)
async def test_stale_fence_or_expired_lease_rolls_back(binding, statement):
    identity, lease, claim = binding
    sessions = Sessions(claim)
    sessions.values[statement] = None
    with pytest.raises(PollReceiptDenied):
        await PostgreSQLPolling(sessions=sessions).record(
            identity=identity, lease=lease, request=receipt(claim, PollState.SUCCEEDED)
        )
    assert sessions.calls[-1][0] == "rollback"
    assert queries.DISPATCH_OUTBOX not in [x[0] for x in sessions.calls]


@pytest.mark.asyncio
async def test_claim_rechecks_live_lease_and_draining_can_report(binding):
    identity, lease, claim = binding
    repository, leases = AsyncMock(), AsyncMock()
    repository.claim.return_value = claim
    repository.record.return_value = True
    service = PollService(repository=repository, leases=leases)
    leases.get_live.return_value = lease.model_copy(update={"auth_version": 2})
    with pytest.raises(PollClaimDenied):
        await service.claim(
            identity=identity, request=PollClaimRequest(instance_id=lease.instance_id)
        )
    repository.claim.assert_not_awaited()
    leases.get_live.return_value = lease.model_copy(update={"ready": False, "draining": True})
    with pytest.raises(PollClaimDenied):
        await service.claim(
            identity=identity, request=PollClaimRequest(instance_id=lease.instance_id)
        )
    assert (await service.record(identity=identity, request=receipt(claim))).recorded
    leases.get_live.side_effect = [lease, None]
    with pytest.raises(PollClaimDenied):
        await service.claim(
            identity=identity, request=PollClaimRequest(instance_id=lease.instance_id)
        )


def test_receipt_rejects_raw_urls_and_inconsistent_result_counts(binding):
    _, _, claim = binding
    data = receipt(claim).model_dump()
    for update in (
        {"state": "succeeded"},
        {"result_count": 1},
        {"result_count": True},
        {"result_refs": ["https://secret.invalid"]},
    ):
        with pytest.raises(ValidationError):
            PollReceiptRequest.model_validate({**data, **update})


def executor(binding):
    _, lease, claim = binding
    control, adapter = AsyncMock(), AsyncMock()
    runtime = SimpleNamespace(lease=lease, require_ready=MagicMock())
    control.claim_poll.return_value = PollClaimResponse(claim=claim)
    control.poll_credentials.return_value = SubmitCredentialResponse(
        account_id=claim.account_id, credential_version=1, api_key=SecretStr("fixture-key")
    )
    control.record_poll.return_value = PollReceiptResponse(recorded=True)
    adapter.poll.return_value = PollResult(
        state="succeeded", result_refs=("https://secret.invalid?token=fixture",)
    )
    return (
        PollExecutor(runtime=runtime, control=control, adapter=adapter),
        control,
        adapter,
        runtime,
    )


@pytest.mark.asyncio
async def test_executor_only_polls_known_id_and_reports_count(binding):
    _, _, claim = binding
    service, control, adapter, runtime = executor(binding)
    assert (await service.run_once()).state == "succeeded"
    adapter.poll.assert_awaited_once()
    adapter.submit.assert_not_awaited()
    assert adapter.poll.await_args.args[0] == claim.external_task_id
    report = control.record_poll.await_args.args[0]
    assert report == receipt(claim, PollState.SUCCEEDED)
    assert "secret.invalid" not in repr(report)
    assert runtime.require_ready.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["empty", "account", "lease", "upstream", "receipt"])
async def test_executor_failure_is_not_a_second_submission(binding, stage):
    service, control, adapter, runtime = executor(binding)
    expected = ControlUnavailable
    if stage == "empty":
        control.claim_poll.return_value = PollClaimResponse(claim=None)
        assert await service.run_once() is None
    else:
        if stage == "account":
            control.poll_credentials.return_value = (
                control.poll_credentials.return_value.model_copy(update={"account_id": uuid4()})
            )
        elif stage == "lease":
            expected = WorkerLeaseLost
            runtime.require_ready.side_effect = [None, WorkerLeaseLost()]
        elif stage == "upstream":
            expected = TimeoutError
            adapter.poll.side_effect = TimeoutError()
        else:
            control.record_poll.side_effect = ControlUnavailable()
        with pytest.raises(expected):
            await service.run_once()
    assert adapter.poll.await_count == (1 if stage in ("upstream", "receipt") else 0)
    assert control.record_poll.await_count == (1 if stage == "receipt" else 0)
    adapter.submit.assert_not_awaited()


def test_poll_queries_require_due_known_task_and_fence():
    sql = str(queries.POLL_LOCK_GENERATION.compile(dialect=dialect()))
    assert "FOR UPDATE OF g SKIP LOCKED" in sql
    assert "external_task_id IS NOT NULL" in sql and "next_poll_at <=" in sql
    assert "fence = fence + 1" in str(queries.POLL_BIND_ATTEMPT)
    assert "lease_expires_at > clock_timestamp()" in str(queries.POLL_FINISH_ATTEMPT)
    assert "a.poll_claimed_at IS NOT NULL" in str(queries.AUTHORIZE_ATTEMPT_CREDENTIAL)


@pytest.mark.asyncio
async def test_poll_sdk_http_to_control_and_mock_provider(binding, tmp_path):
    import httpx
    from ai_api.routes.attempts.dependencies import get_credential_broker, get_poll_service
    from ai_api.routes.attempts.router import router
    from ai_api.routes.service_auth.dependencies import get_service_identity
    from ai_api.types.dataclasses.credential_broker import CredentialGrant
    from ai_api.types.dataclasses.credentials import ProviderSecrets
    from ai_api.types.enums.credential_broker import CredentialPhase
    from ai_http.base import BaseHTTPClient
    from ai_provider_sdk.client import BaseProviderClient
    from ai_provider_sdk.control import ControlClient
    from ai_provider_sdk.types.dtos import CredentialContext
    from ai_types.dtos.v1.messages import SubmitPayload
    from fastapi import FastAPI
    from mock_upstream.adapter import MockAdapter
    from mock_upstream.app import create_app

    identity, lease, claim = binding
    app = FastAPI()
    app.include_router(router)
    broker, repository, leases = AsyncMock(), AsyncMock(), AsyncMock()
    leases.get_live.return_value = lease
    broker.issue.return_value = CredentialGrant(
        account_id=claim.account_id,
        credential_version=1,
        secrets=ProviderSecrets(api_key=SecretStr("fixture-only")),
    )
    repository.record.return_value = True
    service = PollService(repository=repository, leases=leases)
    app.dependency_overrides.update(
        {
            get_service_identity: lambda: identity,
            get_poll_service: lambda: service,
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
        submitted = await adapter.submit(
            SubmitPayload(
                operation="text-to-image",
                external_model_id="mock-text-to-image",
                payload={"prompt": "fixture"},
            ),
            CredentialContext(
                account_id=claim.account_id, credential_version=1, api_key=SecretStr("fixture-only")
            ),
            "fixture-idempotency",
        )
        executor = PollExecutor(runtime=runtime, control=client, adapter=adapter)
        for offset, expected in enumerate(("processing", "processing", "succeeded")):
            current = claim.model_copy(
                update={
                    "fence": claim.fence + offset,
                    "external_task_id": submitted.external_task_id,
                }
            )
            repository.claim.return_value = current
            result = await executor.run_once()
            assert result.state == expected
            request = repository.record.await_args.kwargs["request"]
            assert request == receipt(current, PollState(expected))
            assert broker.issue.await_args.kwargs["claim"].phase == CredentialPhase.POLL
        assert repository.record.await_count == 3
        assert len(result.result_refs) == 1
        repository.claim.return_value = None
        assert await executor.run_once() is None
        response = await control_http.post(
            "/internal/v1/attempts/poll-credentials",
            json={
                "attempt_id": str(claim.attempt_id),
                "instance_id": str(lease.instance_id),
                "fence": claim.fence,
            },
        )
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json()["api_key"] == "fixture-only"
