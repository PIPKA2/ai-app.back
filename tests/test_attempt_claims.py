from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.attempt_claims import AttemptClaimRepository
from ai_api.errors.attempt_claims import AttemptClaimUnavailable
from ai_api.services.attempt_claims import AttemptClaimService
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from ai_types.dtos.v1.registry import InstanceLease
from ai_types.enums.claims import ClaimDisposition


def fixture():
    identity = ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider="mock", auth_version=1)
    lease = InstanceLease(
        instance_id=uuid4(),
        service_id=identity.id,
        provider="mock",
        adapter_version="1.0",
        manifest_version=2,
        manifest_digest="a" * 64,
        auth_version=1,
        ready=True,
        draining=False,
    )
    generation_id = uuid4()
    command = SubmitCommand(
        schema_version=1,
        message_id=uuid4(),
        type="attempt.submit",
        occurred_at=datetime.now(UTC),
        correlation_id=generation_id,
        generation_id=generation_id,
        attempt_id=uuid4(),
        provider="mock",
        account_id=uuid4(),
        fence=1,
        payload=SubmitPayload(
            operation="text-to-video", external_model_id="fixture", payload={"prompt": "fixture"}
        ),
    )
    return identity, lease, command


class Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def mappings(self):
        return self

    def one_or_none(self):
        return self.value


class Sessions:
    def __init__(self, overrides=None):
        self.events = []
        self.responses = {
            queries.CLAIM_COMMAND: 1,
            queries.CLAIM_LOCK_GENERATION: {"status": "dispatched", "within_deadline": True},
            queries.CLAIM_LOCK_ATTEMPT: {
                "status": "reserved",
                "fence": 1,
                "worker_service_id": None,
                "external_task_id": None,
                "manifest_version": 2,
                "manifest_digest": "a" * 64,
            },
            queries.CLAIM_INBOX_EXISTS: None,
            queries.CLAIM_AUTHORIZE: 1,
            queries.CLAIM_BIND_ATTEMPT: 1,
            queries.CLAIM_INSERT_INBOX: 1,
        }
        self.responses.update(overrides or {})

    async def execute(self, statement, params):
        self.events.append(statement)
        assert params["fence"] == 1 and params["provider"] == "mock"
        return Result(self.responses[statement])

    @asynccontextmanager
    async def transaction(self):
        self.events.append("begin")
        try:
            yield self
        except BaseException:
            self.events.append("rollback")
            raise
        else:
            self.events.append("commit")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides, expected",
    [
        ({}, ClaimDisposition.CLAIMED),
        ({queries.CLAIM_COMMAND: None}, ClaimDisposition.REJECT),
        ({queries.CLAIM_INBOX_EXISTS: 1}, ClaimDisposition.DUPLICATE),
        ({queries.CLAIM_AUTHORIZE: None}, ClaimDisposition.RETRY),
    ],
)
async def test_claim_transaction(overrides, expected):
    identity, lease, cmd = fixture()
    sessions = Sessions(overrides)
    result = await AttemptClaimRepository(sessions=sessions).claim(
        identity=identity, lease=lease, command=cmd
    )
    assert result is expected
    assert sessions.events[-1] == "commit"
    if expected is ClaimDisposition.CLAIMED:
        assert sessions.events[-3:-1] == [queries.CLAIM_BIND_ATTEMPT, queries.CLAIM_INSERT_INBOX]
    else:
        assert queries.CLAIM_BIND_ATTEMPT not in sessions.events


@pytest.mark.asyncio
async def test_inbox_conflict_rolls_back_binding():
    identity, lease, cmd = fixture()
    sessions = Sessions({queries.CLAIM_INSERT_INBOX: None})
    with pytest.raises(AttemptClaimUnavailable):
        await AttemptClaimRepository(sessions=sessions).claim(
            identity=identity, lease=lease, command=cmd
        )
    assert sessions.events[-1] == "rollback"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", [{"ready": False}, {"draining": True}, {"auth_version": 2}, {"service_id": uuid4()}]
)
async def test_lease_mismatch_never_reaches_database(change):
    identity, lease, cmd = fixture()

    class Leases:
        async def get_live(self, **kwargs):
            return lease.model_copy(update=change)

    sessions = Sessions()
    service = AttemptClaimService(
        repository=AttemptClaimRepository(sessions=sessions), leases=Leases()
    )
    assert (
        await service.accept(identity=identity, instance_id=lease.instance_id, command=cmd)
        is ClaimDisposition.RETRY
    )
    assert not sessions.events


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change, expected",
    [
        ({"fence": 2}, ClaimDisposition.REJECT),
        ({"status": "submitting"}, ClaimDisposition.REJECT),
        ({"worker_service_id": uuid4()}, ClaimDisposition.REJECT),
        ({"manifest_digest": "b" * 64}, ClaimDisposition.RETRY),
    ],
)
async def test_claim_rejects_stale_attempt_or_manifest(change, expected):
    identity, lease, cmd = fixture()
    sessions = Sessions()
    sessions.responses[queries.CLAIM_LOCK_ATTEMPT].update(change)
    result = await AttemptClaimRepository(sessions=sessions).claim(
        identity=identity, lease=lease, command=cmd
    )
    assert result is expected
    assert queries.CLAIM_BIND_ATTEMPT not in sessions.events
    assert queries.CLAIM_INSERT_INBOX not in sessions.events
