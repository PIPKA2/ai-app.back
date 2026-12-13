# Internal attempt handoff and submit intent v1

These endpoints are Control-only and use the service Bearer session. The Gateway
must not expose them. No upstream operation or plaintext credential delivery is
wired by this increment. Consumers and recovery are not automatically started.

## POST /internal/v1/attempts/claim

Body: `instance_id` (UUID) and `command` (the exact version-1 SubmitCommand from
outbox). Response: `{"disposition":"claimed"}` (or duplicate, retry, reject).
The original command is compared to the durable outbox row. Claim and inbox
receipt are committed together; duplicate does not grant another submission.
An invalid service session returns 401, invalid body 422, storage failure 503.
The SDK ControlClient implements the existing DurableCommandHandler contract.

## POST /internal/v1/attempts/submit-intent

```json
{
  "generation_id": "00000000-0000-4000-8000-000000000001",
  "attempt_id": "00000000-0000-4000-8000-000000000002",
  "instance_id": "00000000-0000-4000-8000-000000000003",
  "fence": 1
}
```

A single successful request returns 200 with `external_idempotency_key` from the
attempt. It is not a credential or an authorization to bypass the future broker.
Redis lease ownership/readiness and exact manifest are checked. The transaction
locks generation then attempt, verifies binding, service auth version, fence,
expiry, route/credential/account eligibility and both held reservations. It
changes attempt and generation to `submitting`, extends the attempt lease to
30 seconds, increments generation version, writes event and outbox. A second
Redis read after commit fails closed if the lease changed. `submitted_at` is
left for future confirmed upstream submission. Response 409 means no new grant;
503 means no confirmed permission, even if the DB transaction committed. The
SDK never automatically retries this operation. No permission may be inferred
from an ambiguous or lost response. Responses carry Cache-Control: no-store.

## Expired submit intents

Operator-only `uv run --package ai-api ai-recover-intents-once` checks a bounded
batch (20) of expired submitting attempts without an external task ID. It locks
generation before attempt with SKIP LOCKED and transitions to attempt `unknown`
and generation `needs_reconciliation`, with error `SUBMIT_OUTCOME_UNKNOWN`,
event and outbox in the same transaction. Neither wallet hold nor account cost
or slot is released. Never retry an external submit merely because a lease expired.
New event types: `generation.submitting`, `generation.needs_reconciliation`.

## Scope and remaining work

No migration required. Still needed: safe recovery of reserved claims that never
reached intent, confirmed external task ID persistence and late-result policy,
credential grant transport and worker execution, poll leases, reconciliation of
ambiguous requests, RabbitMQ topology/ACLs and live end-to-end verification.
Do not enable the production consumer until those paths are wired and tested.

Unit tests: `pytest tests/test_submit_intents.py tests/test_attempt_claims.py`.
Opt-in disposable PostgreSQL: `TEST_BILLING_DATABASE_URL=... pytest tests/test_dispatcher_postgresql_integration.py`.
