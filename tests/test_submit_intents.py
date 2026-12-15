from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.submit_intents import PostgreSQLSubmitIntents
from ai_api.errors.attempt_claims import AttemptClaimUnavailable, SubmitIntentDenied
from ai_api.services.attempt_claims import SubmitIntentService
from ai_api.services.outbox import OutboxRelay
from ai_api.types.dataclasses.outbox import OutboxLease
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_http.base import BaseHTTPClient
from ai_provider_sdk.control import ControlClient
from ai_provider_sdk.errors import ControlConflict, ControlUnavailable
from ai_types.dtos.v1.attempts import SubmitIntentRequest
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from ai_types.dtos.v1.registry import InstanceLease
from ai_types.enums.claims import ClaimDisposition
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
    request = SubmitIntentRequest(
        generation_id=uuid4(), attempt_id=uuid4(), instance_id=lease.instance_id, fence=1
    )
    return identity, lease, request


class Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def mappings(self):
        return self

    def all(self):
        return self.value


class Sessions:
    def __init__(self, request, overrides=None):
        self.calls = []
        self.responses = {
            queries.INTENT_LOCK_GENERATION: 1,
            queries.INTENT_LOCK_ATTEMPT: str(request.attempt_id),
            queries.CLAIM_AUTHORIZE: 1,
            queries.INTENT_UPDATE_ATTEMPT: request.attempt_id,
            queries.INTENT_UPDATE_GENERATION: 2,
            queries.INTENT_EVENT: None,
            queries.DISPATCH_OUTBOX: None,
            queries.INTENT_EXPIRED_GENERATIONS: [{"id": request.generation_id, "state_version": 2}],
            queries.INTENT_EXPIRED_ATTEMPT: request.attempt_id,
            queries.INTENT_QUARANTINE_ATTEMPT: request.attempt_id,
            queries.INTENT_QUARANTINE_GENERATION: 3,
        }
        self.responses.update(overrides or {})

    async def execute(self, statement, params):
        self.calls.append((statement, params.copy()))
        return Result(self.responses[statement])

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
async def test_intent_atomic_transition_and_event(binding):
    identity, lease, request = binding
    sessions = Sessions(request)
    repo = PostgreSQLSubmitIntents(sessions=sessions)
    assert await repo.begin(identity=identity, lease=lease, request=request) == str(
        request.attempt_id
    )
    assert [x[0] for x in sessions.calls] == [
        queries.INTENT_LOCK_GENERATION,
        queries.INTENT_LOCK_ATTEMPT,
        queries.CLAIM_AUTHORIZE,
        queries.INTENT_UPDATE_ATTEMPT,
        queries.INTENT_UPDATE_GENERATION,
        queries.INTENT_EVENT,
        queries.DISPATCH_OUTBOX,
        "commit",
    ]
    data = sessions.calls[-2][1]
    assert data["payload"]["state_version"] == 2 and data["event_type"] == "generation.submitting"
    assert data["auth_version"] == identity.auth_version
    assert data["manifest_digest"] == lease.manifest_digest
    assert OutboxRelay._body(
        OutboxLease(
            id=data["id"],
            aggregate_id=request.generation_id,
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
@pytest.mark.parametrize(
    "failure",
    [
        queries.INTENT_LOCK_GENERATION,
        queries.INTENT_LOCK_ATTEMPT,
        queries.CLAIM_AUTHORIZE,
        queries.INTENT_UPDATE_ATTEMPT,
        queries.INTENT_UPDATE_GENERATION,
    ],
)
async def test_denied_intent_never_commits_or_issues_new_permission(binding, failure):
    identity, lease, request = binding
    sessions = Sessions(request, {failure: None})
    with pytest.raises(SubmitIntentDenied):
        await PostgreSQLSubmitIntents(sessions=sessions).begin(
            identity=identity, lease=lease, request=request
        )
    assert sessions.calls[-1][0] == "rollback"
    assert queries.DISPATCH_OUTBOX not in [x[0] for x in sessions.calls]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [{"ready": False}, {"auth_version": 2}, {"service_id": uuid4()}, {"instance_id": uuid4()}],
)
async def test_invalid_worker_never_starts_intent(binding, change):
    identity, lease, request = binding
    repo, leases = AsyncMock(), AsyncMock()
    leases.get_live.return_value = lease.model_copy(update=change)
    with pytest.raises(SubmitIntentDenied):
        await SubmitIntentService(repository=repo, leases=leases).begin(
            identity=identity, request=request
        )
    repo.begin.assert_not_awaited()


@pytest.mark.asyncio
async def test_lease_lost_after_commit_does_not_return_permission(binding):
    identity, lease, request = binding
    repo, leases = AsyncMock(), AsyncMock()
    repo.begin.return_value = str(request.attempt_id)
    leases.get_live.side_effect = [lease, None]
    with pytest.raises(SubmitIntentDenied):
        await SubmitIntentService(repository=repo, leases=leases).begin(
            identity=identity, request=request
        )
    repo.begin.assert_awaited_once()


@pytest.mark.asyncio
async def test_expired_intent_is_quarantined_without_releasing_reserves(binding):
    _, _, request = binding
    sessions = Sessions(request)
    assert await PostgreSQLSubmitIntents(sessions=sessions).quarantine_expired(limit=20) == 1
    assert [x[0] for x in sessions.calls] == [
        queries.INTENT_EXPIRED_GENERATIONS,
        queries.INTENT_EXPIRED_ATTEMPT,
        queries.INTENT_QUARANTINE_ATTEMPT,
        queries.INTENT_QUARANTINE_GENERATION,
        queries.INTENT_EVENT,
        queries.DISPATCH_OUTBOX,
        "commit",
    ]
    data = sessions.calls[-2][1]
    assert data["event_type"] == "generation.needs_reconciliation"
    assert data["payload"]["status"] == "needs_reconciliation"


@pytest.mark.asyncio
async def test_quarantine_conflict_rolls_back(binding):
    _, _, request = binding
    sessions = Sessions(request, {queries.INTENT_QUARANTINE_GENERATION: None})
    with pytest.raises(AttemptClaimUnavailable):
        await PostgreSQLSubmitIntents(sessions=sessions).quarantine_expired(limit=20)
    assert sessions.calls[-1][0] == "rollback"


def test_sql_lock_order_and_predicates_and_strict_fence(binding):
    _, _, request = binding
    sql = str(queries.INTENT_LOCK_ATTEMPT.compile(dialect=dialect()))
    for term in (
        "worker_service_id",
        "worker_auth_version",
        "worker_instance_id",
        "lease_expires_at",
        "fence",
        "manifest_digest",
        "status = 'reserved'",
        "external_task_id IS NULL",
    ):
        assert term in sql
    assert "FOR UPDATE OF a" in sql
    assert "FOR UPDATE OF g SKIP LOCKED" in str(queries.INTENT_EXPIRED_GENERATIONS)
    with pytest.raises(ValidationError):
        SubmitIntentRequest.model_validate({**request.model_dump(), "fence": True})


@pytest.mark.asyncio
@pytest.mark.parametrize("lose_reply", [True, False])
async def test_control_client_handoff_and_no_intent_retry(binding, lose_reply):
    identity, lease, request = binding
    command = SubmitCommand(
        schema_version=1,
        message_id=uuid4(),
        type="attempt.submit",
        occurred_at=datetime.now(UTC),
        correlation_id=request.generation_id,
        generation_id=request.generation_id,
        attempt_id=request.attempt_id,
        provider="mock",
        account_id=uuid4(),
        fence=1,
        payload=SubmitPayload(
            operation="text-to-video", external_model_id="fixture", payload={"prompt": "fixture"}
        ),
    )
    calls = []
    access = "svc_" + "a" * 43

    def handle(http_request):
        path = http_request.url.path.rsplit("/", 1)[-1]
        calls.append(path)
        if path == "exchange":
            return httpx.Response(
                200,
                json={
                    "access_token": access,
                    "refresh_token": "svr_" + "b" * 43,
                    "expires_in": 300,
                    "refresh_expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        assert http_request.headers["authorization"] == "Bearer " + access
        if path == "claim":
            return httpx.Response(200, json={"disposition": "claimed"})
        if lose_reply:
            raise httpx.ReadTimeout("lost", request=http_request)
        return httpx.Response(409, json={"error": {"code": "SUBMIT_INTENT_DENIED"}})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handle), base_url="https://control.test"
    ) as http:
        client = ControlClient(
            http=BaseHTTPClient(client=http),
            service_id=identity.id,
            bootstrap_secret=SecretStr("b" * 43),
        )
        await client.authenticate()
        assert (
            await client.accept(command=command, instance_id=lease.instance_id)
            is ClaimDisposition.CLAIMED
        )
        with pytest.raises(ControlUnavailable if lose_reply else ControlConflict):
            await client.begin_submit(request)
    assert calls == ["exchange", "claim", "submit-intent"]
