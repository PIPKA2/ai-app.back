from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.reserved_recovery import PostgreSQLReservedRecovery
from ai_api.errors.attempt_claims import AttemptClaimUnavailable
from ai_api.services.outbox import OutboxRelay
from ai_api.types.dataclasses.outbox import OutboxLease
from ai_types.dtos.v1.messages import SubmitCommand


class Result:
    def __init__(self, value):
        self.value = value

    def mappings(self):
        return self

    def all(self):
        return self.value

    def one_or_none(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value


class Sessions:
    def __init__(self):
        self.generation_id, self.attempt_id, self.account_id = uuid4(), uuid4(), uuid4()
        self.calls = []
        self.results = {
            queries.RESERVED_RECOVERY_GENERATIONS: [{"id": self.generation_id, "state_version": 2}],
            queries.RESERVED_RECOVERY_ATTEMPT: {
                "id": self.attempt_id,
                "account_id": self.account_id,
                "fence": 3,
                "provider": "mock",
                "operation": "text-to-video",
                "external_model_id": "mock-video",
                "request_payload": {"prompt": "fixture"},
            },
            queries.RESERVED_RECOVERY_RESET: 4,
            queries.RESERVED_RECOVERY_VERSION: 3,
            queries.INTENT_EVENT: None,
            queries.DISPATCH_OUTBOX: None,
        }

    @asynccontextmanager
    async def transaction(self):
        try:
            yield self
        except BaseException:
            self.calls.append(("rollback", {}))
            raise
        else:
            self.calls.append(("commit", {}))

    async def execute(self, statement, params):
        self.calls.append((statement, params.copy()))
        return Result(self.results[statement])


@pytest.mark.asyncio
async def test_recover_same_attempt_with_new_fence_and_no_financial_writes():
    sessions = Sessions()
    assert await PostgreSQLReservedRecovery(sessions=sessions).recover_expired(limit=20) == 1
    assert [statement for statement, _ in sessions.calls] == [
        queries.RESERVED_RECOVERY_GENERATIONS,
        queries.RESERVED_RECOVERY_ATTEMPT,
        queries.RESERVED_RECOVERY_RESET,
        queries.RESERVED_RECOVERY_VERSION,
        queries.INTENT_EVENT,
        queries.DISPATCH_OUTBOX,
        queries.DISPATCH_OUTBOX,
        "commit",
    ]
    row = sessions.calls[-2][1]
    command = SubmitCommand.model_validate(row["payload"])
    assert (command.generation_id, command.attempt_id, command.account_id, command.fence) == (
        sessions.generation_id,
        sessions.attempt_id,
        sessions.account_id,
        4,
    )
    assert OutboxRelay._body(
        OutboxLease(
            id=row["id"],
            aggregate_id=command.generation_id,
            event_type=row["event_type"],
            exchange_name=row["exchange"],
            routing_key=row["routing_key"],
            payload=row["payload"],
            lease_token=uuid4(),
            publish_attempts=1,
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query", [queries.RESERVED_RECOVERY_RESET, queries.RESERVED_RECOVERY_VERSION]
)
async def test_conflicting_recovery_rolls_back(query):
    sessions = Sessions()
    sessions.results[query] = None
    with pytest.raises(AttemptClaimUnavailable):
        await PostgreSQLReservedRecovery(sessions=sessions).recover_expired(limit=20)
    assert sessions.calls[-1][0] == "rollback"
    assert queries.DISPATCH_OUTBOX not in [statement for statement, _ in sessions.calls]


@pytest.mark.asyncio
async def test_no_candidate_no_mutation():
    sessions = Sessions()
    sessions.results[queries.RESERVED_RECOVERY_ATTEMPT] = None
    assert await PostgreSQLReservedRecovery(sessions=sessions).recover_expired(limit=20) == 0
    assert sessions.calls[-1][0] == "commit"
    assert len(sessions.calls) == 3


def test_sql_requires_never_submitted_and_expired_claim():
    for query in (
        queries.RESERVED_RECOVERY_GENERATIONS,
        queries.RESERVED_RECOVERY_ATTEMPT,
        queries.RESERVED_RECOVERY_RESET,
    ):
        sql = str(query)
        for term in (
            "a.status = 'reserved'"
            if query != queries.RESERVED_RECOVERY_RESET
            else "status = 'reserved'",
            "submitted_at IS NULL",
            "external_task_id IS NULL",
            "lease_expires_at <= clock_timestamp()",
        ):
            assert term in sql
    assert "FOR UPDATE OF g SKIP LOCKED" in str(queries.RESERVED_RECOVERY_GENERATIONS)
    assert "fence = fence + 1" in str(queries.RESERVED_RECOVERY_RESET)
