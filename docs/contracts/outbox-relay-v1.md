# Outbox Relay v1 (Stage 10, part 1)

## Process and storage

The gateway and dispatcher already persist events and commands in
`integration.outbox` atomically with their business transactions. This relay is a
separate, bounded, operator-invoked process (`ai-outbox-once`); it needs PostgreSQL
and RabbitMQ, not Redis. It does not create generation attempts, change wallets,
release reservations or call provider APIs. No schema change is needed after 0019.

1. Claim one eligible unpublished row under `FOR UPDATE SKIP LOCKED`, set a fresh
   UUID lease token with a 30 second DB-clock deadline and increment the attempt count.
   Commit before any broker I/O. Multiple relay processes can claim distinct rows.
2. Validate the route and envelope identity, serialize JSON without secrets or driver
   details in logs (body is not logged), and publish with a 5 second timeout.
   Use persistent AMQP messages, `message_id = outbox.id`, publisher confirms,
   `mandatory=True`, and `on_return_raises=True`. Unroutable or unconfirmed messages
   are failures, not success.
3. After ACK, update `published_at` only if the same lease token is still current
   and unexpired. On an expected publish failure or malformed row, defer with a
   bounded exponential backoff (2–300 seconds), fenced by the same token. No row is
   silently deleted or discarded. Log only the ID, attempt count and failure class.
4. If the process stops, the lease expires; if the DB commit fails after ACK, the
   row may be republished with the same ID. A stale process cannot confirm or defer
   a new owner's lease. A single invocation claims at most 20 rows.

This is **at-least-once**, not exactly-once or ordered delivery. Confirmed publication
means broker acceptance, not consumer processing or upstream execution. Expiry can
allow duplicate delivery if an earlier publisher resumes after losing ownership.
Consumers must use `integration.inbox` with the original message ID and a durable
attempt claim, and atomically commit business state before ACK. State versions must
prevent outdated events from rolling back current state. Those consumers, retries
of upstream operations, dead-letter policy and automatic dispatcher/recovery loops
are not enabled by this commit.

## Allowed routing

| Exchange (durable) | Type | Routing key | Envelope |
|---|---|---|---|
| `generation.commands.v1` | direct | `generation.<provider>.v1` | `SubmitCommand` schema 1, `attempt.submit` |
| `generation.events.v1` | topic | `generation.created` or `generation.dispatched` | schema 1, `event_id`, `generation_id` |

The command ID and correlation/generation IDs must match the stored row; the command
provider must match the routing key. Event ID, generation ID, schema version and
routing key must agree with the row. New message types must extend this explicit
contract. Invalid rows remain unpublished, with capped retry delay and diagnostics;
operator correction or quarantine workflow is future work.

## Operator runbook

Do not enable automatic production publication until durable consumers and recovery
are deployed. Provision exchanges and durable provider/analytics queues in an isolated
broker vhost before trying publication. Bind each provider queue to its exact command
routing key, and the event queue to `generation.#`; use an approved topology/ACL
provisioner. This relay intentionally does not declare or modify topology. Do not use
bootstrap admin credentials in production; grant the relay write-only access to the
approved exchanges, no consume/configure privileges. Workers must not share the relay
identity. TLS should be used outside a protected local environment.

The one-shot process reads runtime environment variables `POSTGRES_HOST`,
`POSTGRES_DB`, `POSTGRES_CORE_USER`, `POSTGRES_CORE_PASSWORD`, `RABBITMQ_HOST`,
`RABBITMQ_USER`, `RABBITMQ_PASSWORD`, and optional `RABBITMQ_PORT`,
`RABBITMQ_VIRTUALHOST`, `RABBITMQ_SSL`. No credential files or secrets are committed.

```sh
uv run --package ai-api ai-outbox-once
```

Output contains only counts (`confirmed`, `deferred`, `lost`). Nonzero exit status
means failure/defer/lost ownership; unpublished rows remain available for retry.
No automatic production schedule is configured. Unroutable messages will be retried;
monitor unpublished age, attempts and backlog before enabling a scheduler. This
commit adds neither a metrics endpoint nor a dead-letter queue.

## Verification

`pytest tests/test_outbox.py` exercises confirm ordering, ambiguous publish,
post-ACK DB failure, same-ID retries, lease fencing, cancellation, invalid routes,
retry bounds, SQL shape, and the publisher adapter using fakes. It is not a broker test.

Opt-in live tests: `TEST_OUTBOX_DATABASE_URL` points to a dedicated empty migrated
PostgreSQL database (test role must be able to delete its fixtures), and
`TEST_OUTBOX_AMQP_URL` to an isolated test broker vhost with topology permissions.
Never set these to production. Run:

```sh
pytest tests/test_outbox_postgresql_integration.py tests/test_outbox_rabbitmq_integration.py
```

These exercise concurrent claims, expiry/stale token checks, durable AMQP publish,
message identity, persistent delivery and mandatory return. They have not been run
in the development environment without the live services.
