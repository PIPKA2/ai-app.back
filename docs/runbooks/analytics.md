# Stage 13 — generation event ingestion (part 1)

## Boundaries

PostgreSQL remains authoritative for generation state, wallets, reservations and
billing. ClickHouse is an asynchronous projection; Gateway readiness and
settlement do not depend on it. The analytics process runs separately from
Gateway, Control, Control Runtime and provider workers. It has no PostgreSQL
credentials, user tokens, provider credentials or storage access.

```text
PG transaction -> durable outbox -> confirmed RabbitMQ publisher
  -> generation.events.v1 -> generation.analytics.v1
  -> independent analytics consumer -> analytics.domain_events
```

The existing generation/worker fact tables remain unchanged; the new canonical
table is `analytics.domain_events`. It captures the generation transition
contract, not yet all billing, provider health or terminal cost facts.

## Immutable contract and exact reporting

The version 1 generation event is validated on both ends. The relay derives
`occurred_at` from the persisted outbox creation timestamp and `event_type`
from the durable routing key. The event id is the outbox id. Commands retain
their existing contract. The consumer checks exchange, routing key, AMQP
message id, size and allowed payload fields before insertion. Unknown fields
and invalid transitions are rejected, never copied as arbitrary JSON. No
prompts, account credentials, email, tokens, external results or signed URLs
are stored in this table.

Replays use the same id and timestamp, including microseconds. ReplacingMergeTree
merges are eventually consistent, not an exactly-once delivery guarantee.
Use FINAL with a bounded date range and uniqExact(generation_id) for terminal
counts. Do not sum additive materialized views over raw deliveries. Report
queries are prepared in analytics_queries.py; authenticated admin HTTP reports,
actual ingestion backlog/lag and typed fact projections are follow-up work.

## Provision and start

1. Start the normal infrastructure and provision the existing durable
   generation.analytics.v1 quorum queue using rabbitmq-provision.
2. Run make clickhouse-migrate using the operator migration identity. Migrations
   are idempotent and now recorded by version/file name and SHA-256. Run one
   migration operator at a time; DDL and its ledger insert are not atomic.
   Existing pre-ledger installations execute the old IF NOT EXISTS statements
   once; independently verify the existing schema before adopting it.
3. Provision a dedicated ClickHouse identity with INSERT on
   analytics.domain_events only, and a distinct RabbitMQ user without
   management tags. The latter must be reserved for analytics, not a publisher,
   operator or provider worker. Do not commit passwords or print the effective
   Compose environment.
4. Inject CLICKHOUSE_INGEST_USER, CLICKHOUSE_INGEST_PASSWORD,
   ANALYTICS_RABBITMQ_USER and ANALYTICS_RABBITMQ_PASSWORD through the trusted
   runtime environment, plus existing infrastructure bootstrap configuration.
5. Run make analytics-up. Its prerequisite make analytics-provision installs
   a dedicated quarantine queue/binding, an analytics-specific DLX policy and
   consumer-only permissions without redeclaring or deleting the existing queue.
   Inspect existing RabbitMQ policies first: this operator-owned policy must
   not conflict with another policy. Never use a shared runtime user.
6. Inspect make analytics-logs and the broker's ready/unacked queue depth.

The Compose overlay is explicit. Core containers do not need to restart to add
analytics. For production secure network transport, independent migration,
insert and read roles, resource limits, readiness and retention policies
remain required.

## Failure and replay behavior

The consumer collects at most 500 deliveries or one second per batch and
synchronously inserts rows. It acknowledges individual deliveries only after
a successful response. During ClickHouse failure, it holds that bounded
unacknowledged batch and retries with bounded exponential backoff; it does
not repeatedly NACK during an outage. Shutdown or a broker disconnect can
redeliver unacknowledged messages. Lost ACKs may insert duplicates, which exact
queries handle. Invalid envelopes are rejected to a restricted quarantine
queue; raw messages and exception input values are never logged by the
application. Restrict operator access to quarantine and define a retention
policy before production.

Older broker envelopes created before this change lack occurred_at. Never
invent their time from delivery time. They are rejected to quarantine, not
written to ClickHouse. Before enabling on an existing installation, preserve
the canonical PostgreSQL outbox rows and plan a controlled replay using their
original ids and creation timestamps. Automated replay of published history
is not implemented in this increment. The queue and quarantine must not be
purged to conceal missing data.

## Verification

The unit suite covers strict wire validation, stable projection, insert-before-
ACK ordering, transient retry, shutdown without ACK, quarantine and migration
checksum mismatch. The M3 analytics contracts GitHub workflow exercises the
real broker and ClickHouse, scoped consumer/writer and duplicate rows before
merges, along with repeat migration. The full ten-minute ClickHouse outage
test, PG/CH reconciliation, published-event replay, terminal credit/cost/
health projections and admin dashboard lag remain open. Record actual
workflow results before declaring Stage 13 accepted.
