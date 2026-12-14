# Stage 10 part 2 — FastStream consumer boundary and durable claim

## Decision

Use `faststream[rabbit]>=0.7.7,<0.8` in the shared provider SDK for subscribers,
manual acknowledgement, bounded prefetch, and later worker lifecycle integration.
FastStream itself uses aio-pika. Keep the existing aio-pika outbox publisher;
its explicit AMQP Basic.Ack and mandatory return checks remain unchanged. Do not
replace the outbox/inbox or database transaction boundaries with framework hooks.
No FastAPI integration package is needed: worker processes are separate.

References (reviewed 2026-12-14):
- https://pypi.org/project/faststream/0.7.7/
- https://faststream.ag2.ai/latest/rabbit/ack/
- https://faststream.ag2.ai/latest/rabbit/prefetch/
- https://faststream.ag2.ai/latest/rabbit/message/
- https://www.rabbitmq.com/docs/confirms

## Transport

`create_command_broker` builds, but does not start, one RabbitBroker with a
passively declared `generation.<provider>.v1` queue, prefetch 4, manual ACK,
raw body decoder, no automatic replies and a 10-second graceful shutdown timeout.
The queue and binding must be provisioned before startup. The worker's own scoped
broker identity should not declare topology. AsyncAPI exposure is not enabled.

`CommandConsumer` checks size (128 KiB), schema 1, AMQP message identity,
exchange/routing key, provider and correlation ID before any Control handoff.
It gates handoff on WorkerRuntime readiness and gives the typed handler five
seconds. The handler returns a `ClaimDisposition`; this is **not** completion of
an upstream generation. ACK is permitted only on a durable database receipt:

| Disposition | AMQP action |
|---|---|
| `claimed` | ACK after committed handoff |
| `duplicate` | ACK, never start another upstream request |
| `retry`, unknown result, lost response | NACK/requeue |
| `reject` or malformed envelope | reject without requeue |

Cancellation propagates without acknowledgement. A lost ACK can redeliver the
same message. Use operator-provisioned quorum queues, finite delivery limit,
monitored dead-letter queues, and delayed retry/recovery policy before starting
consumers. Immediate requeue alone is not a safe production retry policy. DLQ
messages require reconciliation against PostgreSQL, not a new wallet hold.

## Durable claim

The internal `AttemptClaimService` verifies the authenticated service identity
and exact live Redis worker lease before invoking the repository. The repository
compares the full command payload with the original outbox row (published_at
need not be set yet), locks generation then attempt, and checks provider, account,
fence, manifest digest/version, service auth version, active credential/route,
held account and wallet reservations, and deadline. In the same transaction it
sets worker service/instance/auth-version and a 30-second DB-clock lease on the
reserved attempt, then inserts `(attempt.submit.v1, message_id)` into inbox.
A conflict on the final insert rolls back the binding. A duplicate with the
same outbox command never rebinds ownership or returns a fresh authorization.
No credential is returned. No provider I/O, billing change or new migration is
needed. An expired claim is deliberately not stolen by ordinary redelivery.

The attempt remains `reserved`, generation remains `dispatched`. The next
iteration must implement a separate submit intent and recovery path with a
new fence where appropriate. A Redis check and PG commit are not atomic across
stores: live authorization must be rechecked before intent and credential grant.
**Do not start this consumer in production yet.** The Control HTTP endpoint,
ControlClient handler adapter, submit intent, expired claim recovery, credential
endpoint, lifecycle orchestration, ACL provisioning and automatic scheduling
are not wired by this increment. A receipt may be lost after commit; recovery
must use the database, not retry an upstream submit blindly.

For the subsequent Control HTTP wiring and submit-intent/recovery increment, see
[submit-intent-v1.md](submit-intent-v1.md). The production consumer remains off.

## Verification

`pytest tests/test_command_consumer.py tests/test_attempt_claims.py` exercises
transport decisions, validation, cancellation, fail-closed readiness, inbox
rollback and duplicate handling using fakes. The factory import test needs
FastStream installed. `TEST_BILLING_DATABASE_URL` enables the existing disposable
PostgreSQL dispatcher integration test extended with ten competing claims and
one inbox receipt. `TEST_OUTBOX_AMQP_URL` enables the isolated RabbitMQ test
`tests/test_faststream_rabbitmq_integration.py` for actual manual ACK and DLQ.
Never point either variable at production. These live checks require installed
transport dependencies and infrastructure.


## Stage 12 part 9 — opt-in execution

CommandConsumer now accepts an optional typed SubmitExecution dependency.
Only a fresh CLAIMED disposition invokes it, with the original validated
command and claiming instance ID. The five-second claim timeout is separate
from the 25-second execution budget. DUPLICATE never executes. After a durable
claim, normalized or unexpected execution exceptions and timeout are logged
without exception details and ACKed; the database recovery job owns the
reserved/ambiguous distinction. Cancellation propagates without ACK.
A failed ACK may redeliver, but the inbox suppresses execution on duplicates.
No exactly-once external provider guarantee is asserted.

The existing create_command_broker factory can receive this configured consumer.
No automatic broker startup, deployment wiring or recovery scheduling is added.
Do not enable unattended execution until recovery is continuously supervised,
broker topology and ACLs are provisioned, and live infrastructure tests pass.
The claim-only default remains unchanged.

New consumer unit scenarios cover all claim dispositions, execution failure
followed by duplicate delivery, cancellation and timeout. They have been
authored but not run in the repository environment.
