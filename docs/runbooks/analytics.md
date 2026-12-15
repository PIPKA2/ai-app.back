# Stage 13 — generation and financial event ingestion

## Boundaries

PostgreSQL remains authoritative for generation state, wallets, reservations and
billing. ClickHouse is an asynchronous projection; Gateway readiness and
settlement do not depend on it. The analytics process runs separately from
Gateway, Control, Control Runtime and provider workers. It has no PostgreSQL
credentials, user tokens, provider credentials or storage access.

```text
PG transaction -> durable outbox -> confirmed RabbitMQ publisher
  -> generation.events.v1 -> generation.analytics.v1
  -> independent analytics consumer -> analytics.domain_events / billing_events
```

The existing generation/worker fact tables remain unchanged; the new canonical
table is `analytics.domain_events`. It captures the generation transition
contract. The separate billing_events table captures wallet ledger facts.
Provider cost estimates and account health observations have their own tables.
Actual provider charges require independent provider billing evidence.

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
   analytics.domain_events, analytics.billing_events, analytics.provider_cost_events
   and analytics.provider_health_events only, and a distinct RabbitMQ user without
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
original ids and creation timestamps. Published history can now be replayed using the bounded operator command below. The queue and quarantine must not be
purged to conceal missing data.

## Verification

The unit suite covers strict wire validation, stable projection, insert-before-
ACK ordering, transient retry, shutdown without ACK, quarantine and migration
checksum mismatch. The M3 analytics contracts GitHub workflow exercises the
real broker and ClickHouse, scoped consumer/writer and duplicate rows before
merges, along with repeat migration. The full ten-minute ClickHouse outage
test, complete PG/CH reconciliation, historical ledger backfill, authoritative vendor charge
integration and admin dashboard lag remain open. Record actual
workflow results before declaring Stage 13 accepted.

Verified on commit 0cd4acb9e966f2acec2ee984946ee608e107a1d2:
- [CI](https://github.com/PIPKA2/ai-app.back/actions/runs/49665302133): 515 passed, 17 skipped, Ruff and MyPy passed.
- [PostgreSQL/Redis/RabbitMQ](https://github.com/PIPKA2/ai-app.back/actions/runs/49665302198): 16 passed; repeated replay preserves outbox, ledger facts match committed operations and rollback leaves no extra event.
- [ClickHouse/RabbitMQ](https://github.com/PIPKA2/ai-app.back/actions/runs/49665302159): 20 passed; duplicate financial and generation events do not inflate exact reports before merges.


## Historical replay

Apply PostgreSQL migration 0024 first. Create a dedicated login with CONNECT
on ai_app, USAGE on integration and SELECT on
integration.published_analytics_events only. Grant no access to the underlying
outbox, credential tables or write privileges. A separate RabbitMQ identity
must have no management tags and only publish permission to generation.events.v1.
The view contains published events only; the replay validator refuses commands.
Run provision and ClickHouse migrations before replay. Inject the four
REPLAY_POSTGRES_USER/PASSWORD and REPLAY_RABBITMQ_USER/PASSWORD values at runtime.

```bash
docker compose --env-file /dev/null -f docker-compose.yaml \
  -f docker-compose.replay.yaml --profile replay run --rm --build analytics-replay \
  --start 2026-12-01T00:00:00Z --end 2026-12-02T00:00:00Z --limit 10000
```

This is dry-run; add --execute to publish. Windows are half-open and bounded
to 31 days, 10,000 events per invocation, with keyset pages of at most 200.
The job never updates outbox state and stops at the first invalid row or
unconfirmed publication. A limit hit exits nonzero; split the interval.
Re-running is safe: the event identity and timestamp are unchanged.
Read-committed pages are not a frozen snapshot; repeat the closed interval
after all late transactions have published. Rows removed by retention cannot
be recovered this way. Dry-run validates schema, not broker delivery.

## Wallet ledger facts

LedgerRepository.append inserts a billing.ledger.recorded event in the same
PG transaction as the ledger row. Its id and occurrence time are the ledger
id and created_at. The event includes wallet/user UUID references, optional
generation id, unit, entry kind, both signed deltas and balances after the
operation. It excludes actor, email, free-text reason and operation key.
UUIDs remain pseudonymous personal data; access and retention need a policy.
The broker binds billing.# to the existing analytics queue. Apply the binding
and the billing table migration, then deploy the upgraded consumer before
upgrading publishers. The older consumer does not understand billing events.

Exact billing totals use FINAL, separate units and Int128 sums. Holds and
releases move credits between available and reserved; captures reduce total
credits. Captured credits are not monetary revenue. No historical ledger
backfill is implicit: use the explicit legacy-ledger replay source below.
Do not use partial history as a complete financial report.


## Provider cost and health facts

A successful dispatch reservation atomically records a provider_cost_events
estimate in PostgreSQL and its outbox event, keyed by attempt. Retries of a
reservation cannot create another estimate for the same attempt. An estimate
records planned cost even if submission never occurs; it is not an expense
or actual vendor charge. Never infer a charge from a successful generation
or from the difference between two provider balances.

The health scheduler writes a provider.health.observed event in the same
statement as its fenced account update. Rejected stale observations produce
no events. Unavailable accounts preserve their operational balance in
PostgreSQL but publish null observed balance and unit; cooldown_until reflects
the actual committed cooldown. Do not treat the last observed balance as
currently spendable or include disabled accounts based only on history.

The consumer validates exact decimal amounts and keeps 8 fractional digits
in ClickHouse. Cost reports group by provider, unit and cost_kind. Health
reports select the latest complete observation tuple rather than independent
argMax values (which could carry forward a stale non-null balance).

Upgrade the ClickHouse schema (0005, 0006), scoped insert grants and consumer,
then add the provider.# broker binding before deploying updated publishers.
Historical estimates and health observations from before this change are
not backfilled automatically. Real vendor charges, adjustments and FX
conversion remain separate integrations; the DTO does not imply evidence
of actual costs.


## Historical ledger backfill

Apply PostgreSQL migration 0025 and grant the dedicated replay login SELECT
on integration.legacy_ledger_analytics_events. No SELECT on billing tables
is needed. Use the same Compose command as historical replay, adding
--source legacy-ledger and a closed date range; dry-run is still the default.
After inspecting the count, add --execute. The view projects committed ledger
rows without an outbox row of the same id. Rows with pending or published
outbox events remain the responsibility of normal relay or published replay.
This operation is read-only in PostgreSQL and sends exactly the same event
id, timestamp and sanitized payload as the live ledger publisher, so replay
does not double-count. It assumes the wallet unit is immutable (currently
CREDIT); do not change wallet units in place. If rows were deleted under a
retention policy they cannot be recovered. Reconcile the bounded interval
against PostgreSQL before treating history as complete. The index creation
in migration 0025 should be scheduled during a maintenance window for a
large existing ledger.


## Read-only ledger reconciliation

Use a dedicated operator process, not Gateway, Control or the analytics writer.
The PostgreSQL login needs CONNECT, USAGE on integration and SELECT on only
integration.published_analytics_events and integration.legacy_ledger_analytics_events.
Grant a separate ClickHouse login SELECT on analytics.billing_events only.
Neither identity needs writes, broker access, provider credentials or storage access.
Inject RECONCILE_POSTGRES_HOST/DB/USER/PASSWORD and optional PORT, together with
RECONCILE_CLICKHOUSE_HOST/USER/PASSWORD and optional PORT/SECURE, via the trusted
runtime environment. Use trusted secure network transport; the local port defaults
are for disposable infrastructure.

After migrations 0025 and 0004 or later, and after publication/ingestion has caught
up for a closed UTC interval:

```sh
uv run --locked python -m ai_infra.analytics_reconcile \
  --start 2026-12-01T00:00:00Z --end 2026-12-02T00:00:00Z --limit 10000
```

The command reads at most 10,001 rows per source, accepts windows of up to 31 days
and reports expected/observed event IDs, missing, unexpected and mismatched counts.
It compares all sanitized ledger fields, including exact signed credit deltas,
balances and microsecond timestamps; identical raw deliveries collapse, while
conflicting raw deliveries are reported if still present. Nonzero exit means
failure, divergence or truncation. Split large intervals; never interpret a
truncated report as complete. The command does not print UUIDs or payloads and
never repairs data. Unexpected facts can be in-flight, as the source excludes
unpublished outbox rows. The databases are not a single consistent snapshot;
repeat closed windows after the relay and consumer drain. Background merges can
erase evidence of conflicting raw duplicates, and retention can remove source
history. This check covers billing facts only, not every generation/provider
event or a complete financial audit.

## Generation and provider reconciliation

The same CLI accepts `--kind ledger` (default), `generation`, `provider-cost`
or `provider-health`. Run each family separately; limits apply per invocation.
Grant the reconciliation ClickHouse reader SELECT only on the corresponding
canonical table(s): analytics.billing_events, analytics.domain_events,
analytics.provider_cost_events and analytics.provider_health_events. The source
is the existing published_analytics_events view for all non-ledger families.
No migration or writer permission change is required.

```sh
uv run --locked python -m ai_infra.analytics_reconcile --kind generation \
  --start 2026-12-01T00:00:00Z --end 2026-12-02T00:00:00Z
```

Generation compares the committed status, state version and all projected IDs.
Provider cost compares the exact Decimal amount, unit, cost kind and references.
Provider health compares availability, nullable observed balance/unit and
cooldown timestamps at microsecond precision. Historical estimates and health
facts absent from the published outbox are not reconstructed. The reconciliation
covers the four canonical projections, not vendor billing statements or
cross-database transactional consistency. Run after the outbox and consumer drain.

## Additional verified recovery evidence

- [M3 analytics contracts](https://github.com/PIPKA2/ai-app.back/actions/runs/49667994843):
  23 tests passed on the isolated ClickHouse/RabbitMQ stack, including a real
  ClickHouse stop/start while a delivery remained unacknowledged. The consumer
  recovered and the exact event count was one. This was a short outage, not the
  required ten-minute sustained outage gate.


## Administrative reports

The Gateway now exposes [Admin analytics API v1](../contracts/admin-analytics.md).
Enable it only with a dedicated ClickHouse report identity, separate from
migration, ingestion and reconciliation users. Grant SELECT on
analytics.domain_events, analytics.billing_events, analytics.provider_cost_events
and analytics.provider_health_events only; no INSERT, DDL or access to other
tables. Do not reuse the bootstrap or writer account. The API opens a bounded
connection on demand; ClickHouse is not in Gateway or Control readiness.

For local Compose, inject CLICKHOUSE_REPORT_USER and CLICKHOUSE_REPORT_PASSWORD
through the trusted runtime environment and recreate only the API service:

```sh
docker compose -f docker-compose.yaml -f docker-compose.analytics-admin.yaml \
  up -d --build --no-deps api
```

Retain any other deployment overlays already used for the API, such as mock
media staging/download configuration. In production set the nested
ANALYTICS_READ configuration via secure runtime injection, with the trusted
ClickHouse host, port and ANALYTICS_READ__SECURE=true. Without configuration the
reports return 503 while core endpoints remain available. The reports are
limited to four concurrent reads per process, 15-second application deadlines
and bounded ClickHouse execution time, threads and memory. Admin reports are
asynchronous projections, not proof of source completeness. Backlog/lag
telemetry and sustained outage acceptance remain open.

Cross-database reconciliation was verified on commit 92484a87:
[CI](https://github.com/PIPKA2/ai-app.back/actions/runs/49669112957) and
[M3 integration](https://github.com/PIPKA2/ai-app.back/actions/runs/49669112970)
passed with PostgreSQL and ClickHouse scoped readers.


## Operator backlog and ingestion snapshot

Apply PostgreSQL migration 0026. Create a dedicated metrics PostgreSQL login,
grant CONNECT, USAGE on integration, and SELECT only on
integration.analytics_outbox_backlog. No event payload or outbox write access
is needed. The ClickHouse metrics login needs SELECT on the four canonical
tables only. Give the dedicated RabbitMQ metrics identity the management tag
and access to the target vhost with all three AMQP permission patterns
`(?!)` (configure/write/read). This prevents consuming or publishing messages;
management metadata may still be visible for other queues in that vhost.
Keep the management endpoint on a trusted network, prefer TLS, and do not use
the broker administrator or consumer identity.

Inject METRICS_POSTGRES__HOST/DATABASE/USERNAME/PASSWORD (optional PORT),
METRICS_CLICKHOUSE__HOST/DATABASE/USERNAME/PASSWORD (optional PORT/SECURE),
METRICS_RABBITMQ_ORIGIN/USER/PASSWORD/VHOST through the runtime environment.
The ClickHouse database must be analytics.

```sh
uv run --locked python -m ai_infra.analytics_metrics
```

The JSON snapshot reports independently sampled unpublished analytics outbox
counts (pending, ready and leased) and oldest creation time; ready and
unacknowledged counts for the analytics and quarantine queues; and the latest
observed event/insert time and maximum observed delay per fact family in a
rolling 24-hour occurrence window. Replays and clock skew can influence
observed delays. An empty window yields null ages, not zero. Counts are
independent samples, not an atomic pipeline watermark. Missing statistics
or a failed dependency yield ok=false/data=null and a nonzero exit code.
The snapshot is read-only and never participates in application readiness.
The CLI does not start a persistent exporter or alerting service.

## Sustained outage gate

The dedicated M3 sustained ClickHouse outage workflow calls the integration
workflow with sustained_outage=true. It stops the disposable ClickHouse
container for at least 600 seconds, holds an unacknowledged delivery,
publishes 20 more events while stopped, checks broker backlog, restarts
ClickHouse, drains the queue and verifies every event's unique projection.
The ordinary push workflow runs the short restart case only. The sustained
test verifies the analytics transport and projection, not concurrent paid
generation through a deployed Gateway while ClickHouse is down. Record its
actual successful run before declaring the sustained gate passed.


## Core availability during analytics outage

The disposable mock acceptance launcher now stops ClickHouse before Gateway
startup after applying ClickHouse migrations and provisioning a dedicated SELECT-only
report reader. No live ClickHouse connection is expected during Gateway startup. The live HTTP scenario checks
Gateway readiness and an authenticated analytics 503 before and after paid
PNG/MP4 jobs, exact wallet/ledger settlement, private downloads and worker
recovery. The container must remain stopped at both checks. This isolates
the transactional pipeline from the analytics read path. After restarting ClickHouse,
all four reports must return HTTP 200 without a Gateway restart (empty projections,
as no consumer runs in this stack). It does not test
projection catch-up, which is covered separately by the analytics workflow.
Record a successful disposable mock acceptance run before closing this gate.


## Terminal performance, event schema v2

Deploy ClickHouse migration 0007 and the upgraded analytics consumer before
upgrading producers and relay. Terminal generation events from settlement use
schema version 2 on the existing generation.events.v1 exchange. Version 1
remains readable and replayable; its new columns remain NULL. Never synthesize
missing historical facts. The snapshot is committed with settlement and includes
quoted/captured credits, model/provider/account/user references, operation,
normalized terminal error and nullable millisecond timings. No actual vendor
charge or monetary margin is inferred. Queue latency is time from generation
creation to terminal attempt creation (not first dispatch after retries).

GET /admin/v1/analytics/terminal-performance uses the existing bounded start,
end and limit query contract, admin-only access and no-store. It groups v2
terminal events by model/provider/operation after FINAL deduplication, reports
status counts, completed / terminal success rate, exact credit totals as
strings, and p50/p95/p99 for queue, total and attempt durations. Missing timings
are NULL; v1 history is excluded from this endpoint, not counted as zero.
The generation count report continues to include both versions. Retention and
capacity history are separate release requirements.
