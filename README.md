# AI App Backend

M3 — stages 13–14 (in progress): reliable Mock generation baseline, generation and financial analytics,
provider cost estimates and health observations, historical ledger replay.
Python 3.12, uv workspace, hybrid DDD monolith + independent microservices.
No live provider integrations or PSP payments yet.

## Current acceptance status

- [M2 acceptance](docs/runbooks/m2-acceptance.md): the isolated paid PNG/MP4 pipeline,
  private downloads, worker crash recovery and extended concurrent admission/reservation
  passed on recorded baselines. Remaining failure-injection and replica scenarios are open.
- [Stage 13 analytics](docs/runbooks/analytics.md): the independent RabbitMQ-to-ClickHouse
  projection, immutable financial events, scoped replay and exact deduplicated reports
  are implemented. Historical ledger backfill, outage and reconciliation acceptance,
  admin HTTP reports and operator backlog/lag metrics are implemented. Sustained outage
  and paid-core recovery tests passed on recorded baselines.
- [M3 release gate](docs/runbooks/m3-acceptance.md): administrative operations and
  expanded analytics are in progress; remaining requirements and verification are explicit.
- PostgreSQL migration head is 0026; ClickHouse analytics migration head is 0007.
  [GitHub Actions](https://github.com/PIPKA2/ai-app.back/actions) records current test evidence.
- The stage-by-stage notes below describe historical increments, not the present status.
  Later runbooks supersede older statements about missing dependencies and unverified tests.

## Layout

```text
libs/
  config/options/         # BSettings, BOptions, validated shared configuration
  clients/http/           # HTTPConnection and BaseHTTPClient
  datasources/            # PostgreSQL, Redis, ClickHouse connections
  errors/                 # Safe shared exceptions
  tools/                  # Technical helpers
  types/                  # IDs, schemas, versioned DTOs, wire enums, shared protocols
services/
  api/
    src/
      cli/
      config/
        constants.py
        lifespan.py
      handlers/
      middleware/
      routes/
      dependencies/
      datasources/
        postgresql/
          models/
          repositories/
          uow.py
        redis/
          repositories/
          scripts.py
      services/
      types/
        dataclasses/
        protocols/
      app.py
    migrations/
    main.py
    Dockerfile
  infra/                  # Infrastructure smoke runner; future background processes
  providers/
    common/               # Shared provider SDK (installable package)
    mock-upstream/        # Test-only HTTP server
    pika/                 # Reserved; not implemented
    pixverse/             # Private route JSON and draft manifest; disabled
    higgsfield/           # Reserved; not implemented
docs/
tests/
```

Source package names are mapped explicitly by setuptools (`ai_api` -> `src`,
`ai_http` -> `libs/clients/http`, etc.). No imports of generic `src`, no `sys.path` hacks.
Add application/repository modules when implementing real use cases; do not create
empty architectural trees. The API owns transactional domains. Provider workers
must not import it, or access its DB directly. All permanent provider credentials
remain encrypted in PostgreSQL; issued tokens belong exclusively to Redis Auth.

Shared FastAPI dependencies live in `src/dependencies/`; endpoint-specific
dependencies stay in `routes/<group>/dependencies.py`. PostgreSQL ORM and
repositories live under `datasources/postgresql`; Redis has its own repositories
and Lua scripts. ClickHouse-specific persistence belongs in the analytics/infra
owner when implemented, not in the transactional API. Immutable settings and
HTTP error mappings live in `config/constants.py`.

## Local development

```sh
uv python install 3.12
uv lock --python 3.12
uv sync --locked --all-packages
uv run --locked pytest
```

Follow [local infrastructure runbook](docs/runbooks/local-infrastructure.md)
for trusted runtime bootstrap and `make infra-up`, `make api-up`,
`make infra-smoke`. No `.env` with secrets. Both API roles use per-process pools
through a lifespan-bound dependency scope; `/health/live` is process-only, `/health/ready` checks
PostgreSQL and both Redis instances. ClickHouse is outside the critical path.

## Persistence (stage 02, partial)

`make migrate` runs Alembic as the migration role, not the API role. The first
revisions `0001`–`0013` cover identity, wallets, catalog, providers, security,
generation, holds/ledger, integration, operational cost/refund facts,
subscriptions, output metadata and the identity authentication version. Run `make migration-sql` to inspect generated SQL before
applying it. Migrations are immutable snapshots, not imports of current ORM
models. See [stage 02 runbook](docs/runbooks/stage-02-persistence.md).

## Data ownership

See [ADR 0007](docs/adr/0007-data-ownership.md) for the revised storage boundaries.
Provider accounts belong to a platform, and model access is many-to-many.
PostgreSQL stores user balances, payments, subscriptions and generation history.
The initial Redis Auth provider token store encrypts issued access/refresh pairs;
full refresh orchestration and credential broker are not wired yet. ClickHouse
has only generation and worker-task event tables. Run `make clickhouse-migrate`
and `make storage-init` for the telemetry tables and private local media bucket.
Media keys are deterministic per user/generation/attempt/output index. Actual
media uploads and downloads remain stage 12 work.

## Identity and Redis Auth (stage 03, part 1)

Gateway routes: `POST /v1/auth/register`, `/v1/auth/login`, `/v1/auth/refresh`,
`/v1/auth/logout`, and `GET /v1/me`. Registration creates a zero-credit wallet
in the same PostgreSQL transaction. Passwords use Argon2id in a bounded thread
pool. User session tokens are opaque random strings; Redis Auth stores only
SHA-256 digests and session metadata. See the
[identity runbook](docs/runbooks/stage-03-identity.md) for rotation, replay,
logout, TTLs and open acceptance checks.

## Scoped API keys and billing read (stage 03, part 2)

Session-only key issuance/revocation via `/v1/me/api-keys` and
`/v1/me/api-keys/{key_id}`. `GET /v1/me` and `/v1/me/balance` accept the
appropriate API key scopes or a user session. Only key digests are persisted;
raw keys are returned once. Admin routes must require an active user session
and the admin role. See [API contract](docs/contracts/user-api-keys.md)
for scope restrictions and [ADR 0008](docs/adr/0008-code-organization.md)
for the agreed code structure. No balance mutations are exposed.

## Historical verification / limitations (early increments)

- Latest iteration: 31 selected unit, architecture and offline migration tests
  passed on Python 3.13. Full pytest collection was blocked by the missing
  `redis` package; uv installation could not reach PyPI (DNS failure).
  Repository/UoW tests use mocks. Actual PostgreSQL DDL application,
  live Redis, and the new auth HTTP endpoints remain unverified.
- Workspace package installation used local build tools and existing dependencies;
  uv lock cannot resolve Alembic from its offline cache. No fabricated lockfile.
- Stages 00 and 01 acceptance remain open: Docker, target Python 3.12, Ruff/mypy,
  actual driver connectivity, persistence and network isolation not verified.
- Stage 02 is partial: remaining ORM models/repositories,
  database integration tests, and production credential-broker integration are incomplete.
  Stage 03 implementation has begun in parallel; neither stage has passed
  infrastructure acceptance. Admin invalidation operations,
  internal service auth, generation execution and real vendor
  integrations remain unimplemented. GitHub publication uses Git Data API with
  verified tree hashes because direct git transport is unavailable.

## PixVerse discovery (stage 15 preparation)

The [vendor contract](services/providers/pixverse/vendor-contract.md) records the
operator-supplied private API paths. All 14 routes are in versioned JSON, loaded
through a typed registry shared by provider workers. The separate capability
manifest contains no unverified model IDs. No vendor execution is enabled.
See [ADR 0006](docs/adr/0006-provider-endpoint-config.md).

### Stage 03 follow-up

API keys, scoped principal dependencies, balance read, immutable error mapping, `datasources/{models,repositories}`, `types/{dataclasses,protocols,enums}`, `constants` and `errors` are implemented. Provider credential envelope encryption and encrypted-only repository writes are implemented against the existing `security.provider_credentials` schema. KMS integration, broker authorization, refresh rotation and monetary writes are not yet implemented in this increment. User passwords are Argon2id hashes; provider passwords are reversible only through the injected credential cipher. Do not store credentials in provider metadata or configuration files.

### Stage 04 — Wallet / Ledger (part 1)

Implemented transaction-scoped reserve/capture/release, audited administrator
adjustments and user transaction history. See [Billing contract](docs/contracts/billing-v1.md).
Migration head: `0013`. Generation workflows and PSP payments remain pending. The PostgreSQL concurrency acceptance test is opt-in
against a migrated disposable database (`TEST_BILLING_DATABASE_URL`).

Application lifecycle lives in `services/api/src/config/lifespan.py`. Shared
FastAPI providers live in `src/dependencies/{resources,database,security}.py`;
feature-local dependencies stay next to their routers. SQLAlchemy's transaction
factory lives in `src/datasources/postgresql/uow.py` and services accept the
`UnitOfWorkProtocol`, not the concrete adapter.

### Stage 04 — Manual subscriptions (part 2)

See [Subscription API contract](docs/contracts/subscriptions-v1.md). Public plan
listing, own subscription reads, audited manual admin grants/revokes, versioned
state and expiry-aware entitlements are implemented. External payment-provider
subscriptions are protected from manual mutation. Paid renewal, the expiry
worker, real PostgreSQL/Redis acceptance and entitlement enforcement in generation
creation are not yet complete.

### Stage 05: Provider SDK and Apphud preparation

- Test-only HTTP mock adapter and persistent SQLite upstream with idempotent submit, poll, cancel and valid PNG/MP4 fixtures. No real provider traffic.
- Apphud Customers API read-only integration foundation; local versioned product mappings (migration 0014). See `docs/adr/0010-apphud-subscriptions.md`. No webhook endpoint or paid entitlement writer enabled yet.

Application composition now uses `ApplicationFactory` in `config/application.py`
and immutable `ApplicationConfig` router tuples. The shared middleware and
exception handler mapping are registered once in `app.py`; every Gateway or
Control instance receives its own lifespan resource scope and DI overrides.
No connections are stored on a shared factory or in `app.state`.

PostgreSQL shared infrastructure is imported from `libs.datasources.postgresql` (local workspace distribution `libs-datasources-postgresql`); SQLAlchemy and asyncpg remain the database dependencies. Service-owned repositories remain under `services/api/src/datasources/postgresql`.

### Stage 06 — Registry foundation (part 1)

Internal registry service, immutable PostgreSQL discovery snapshots (migration 0015),
validated manifest digests and atomic Redis Runtime instance leases. Ready candidates
are scoped to an exact manifest digest; discovery does not approve catalog routes.
See [registry runbook](docs/runbooks/stage-06-registry.md). Service authentication,
Control API registration routes, actual worker lifecycle and live infrastructure
acceptance are still open.

### Stage 06/07 — Service authentication and registry control (part 1)

Private Control API now provides service bootstrap exchange, rotating service sessions
and authenticated registry operations. Gateway has administrator provisioning, rotation
and enable/disable operations with audit. Migration 0016 adds revocable service
auth versions; lease updates are bound to the service/version. See
[Control API contract](docs/contracts/control-registry-v1.md). Production workload
identity, broker ACL provisioning, worker heartbeat runtime, scoped credential delivery
and external account administration remain pending. No live credentials are included.

### Stage 07 — Provider account administration (part 2)

Administrator-only account creation/listing, status controls, same-provider
model-access mapping and encrypted credential version rotation are implemented.
See [Provider accounts API](docs/contracts/provider-accounts-v1.md). Accounts
start pending and cannot be manually promoted to active. Creation/rotation
require an injected KEK adapter; default resources fail closed. Production KMS,
health checks and attempt-fenced credential delivery remain open.

Explicit SQL and ORM statement builders live in the storage adapter's
`queries.py`; repositories execute those statements with bound parameters,
map results, and own transactional boundaries. ORM unit-of-work writes remain
`session.add()`/tracked entity changes. SQL migration definitions remain local
and immutable. Redis Lua scripts remain in `scripts.py`; registry reply mappings
are operation-specific in `config/constants.py` (unknown replies fail closed).

### Stage 07 — Worker runtime (part 3)

Provider SDK now has a dedicated service-authenticated Control client and an
explicit single-incarnation worker lifecycle. See [Worker runtime](docs/contracts/worker-runtime-v1.md).
Registration starts not ready; heartbeat failure or an ambiguous refresh response
stops local admission. RabbitMQ consumer integration and durable claims remain pending.

### Stage 07 — Attempt-bound credential broker groundwork (part 4)

Migration 0017 persists service identity and auth-version binding for attempt claims.
An internal API-key-only broker checks the durable binding and exact live Redis
lease, decrypts outside the SQL transaction, audits and revalidates. See
[Credential broker authorization](docs/contracts/credential-broker-v1.md).
The HTTP endpoint stays unregistered until the durable claim writer is implemented.
Password/OAuth auth claims, refresh fencing, production KMS and RabbitMQ ACLs remain
pending. No live provider credentials or external requests are included.

### Stage 08 — Catalog, quote and generation admission (part 1)

Owner-scoped generation history/status, approved text-only catalog and fixed-credit quote/create
are implemented. See [Generation API contract](docs/contracts/generations-v1.md). A create transaction
stores the accepted price, generation, hold, ledger, event and outbox atomically; no dispatch is performed.
Real account health, asset uploads, dispatcher and result delivery remain open.

### Stage 08 — Catalog administration and mock contract (part 2)

Admin-session-only creation and enable/disable of providers/models/routes, immutable manifest
approval and fixed-credit price publication with per-model locking and audit. Migration 0018
allows distinct route IDs for each manifest version without altering prior generation snapshots.
Mock manifest v2 and the shared submit envelope now accept `payload.prompt` (optional video
duration). Legacy test-only `input_ref` is incompatible. See [Catalog admin API](docs/contracts/catalog-admin-v1.md)
and its [Postman collection](docs/contracts/catalog-admin-v1.postman_collection.json).

Verification: 136 available tests passed, five live integration tests skipped, four test modules
blocked by missing redis package. PostgreSQL concurrency test prepared but not run; no live
provider/account activation, dispatcher, or broker publication in this stage.

### Stage 09 — Dispatcher reservation (part 1)

`ai-dispatch-once` runs one bounded, operator-triggered batch. Migration 0019 adds
explicit upstream cost and provider concurrency policies (no automatic defaults).
Dispatcher verifies ready authorized manifest leases outside PostgreSQL transactions,
then rechecks the pinned route and reserves account slot/cost together with a first
attempt, generation event and command outbox. No provider I/O or second wallet hold.
Unknown/stale health and balance, missing policies and unimplemented rate limits fail
closed. See [ADR 0011](docs/adr/0011-pagination-and-dispatch.md) for pagination and
pricing decisions, limitations, and remaining scheduler/claim/transport work.

### Stage 10 — Confirmed outbox relay (part 1)

`ai-outbox-once` claims one unpublished message at a time using a PostgreSQL lease
and `SKIP LOCKED`, publishes outside the transaction with mandatory persistent AMQP
messages and publisher confirms, and finalizes only using the same unexpired token.
Uncertain deliveries retry the original message ID after expiry/backoff. See
[Outbox relay contract and runbook](docs/contracts/outbox-relay-v1.md).
The relay is explicitly operator-triggered; production topology/ACL provisioning,
durable consumer claims and inbox, cost/limit administration, verified account
health and scheduler/recovery are pending. No exactly-once guarantee is asserted.

### Stage 10 — FastStream consumer and durable claim (part 2)

Provider SDK includes a FastStream RabbitMQ subscriber factory and an explicit
manual ACK transport boundary. The existing confirmed aio-pika outbox publisher
remains unchanged. The internal claim service validates the original outbox
command and atomically binds the reserved attempt to an authenticated worker
and records its inbox receipt. No new migration is needed. See
[consumer and claim contract](docs/contracts/consumer-claims-v1.md).
The consumer is not started. See Stage 11 below for the subsequent Control API
wiring and remaining recovery requirements. Actual FastStream/RabbitMQ and PostgreSQL tests are opt-in.

### Stage 11 — Control handoff and submit intent (part 1)

Control-only claim and one-shot submit-intent endpoints and SDK methods are
implemented. Intent atomically persists the `submitting` state, event and outbox;
lease/identity/fence/manifest mismatch fails closed. A bounded operator command
`ai-recover-intents-once` quarantines expired ambiguous submissions without releasing
reserves or automatically resubmitting. See [internal attempt contract](docs/contracts/submit-intent-v1.md).
No upstream I/O, credential grant HTTP, external task result persistence or automatic
consumer startup yet. Reserved-claim recovery and production integration remain open.

### Stage 11 — Submit credential and receipt (part 2)

Control-only API-key credential delivery is tied to an authorized submit intent.
Confirmed external task IDs transition the generation and attempt to `processing`,
record the event/outbox and schedule the first poll timestamp atomically. Identical
receipts are read-only replays under the same valid binding. `SubmitExecutor`
connects intent, credential delivery, one upstream request and receipt recording;
only the receipt can be retried. See [submit receipt contract](docs/contracts/submit-receipt-v1.md).
The executor is not enabled in the consumer until reserved-claim recovery and
poll scheduling exist. No production KMS or password/OAuth account authentication
is configured. The default resource factory has no credential key provider.

### Stage 11 — Fenced polling (part 3)

Migration 0020 stores poll claims and immutable normalized observations. A ready
worker requests one due known task through Control, receives a new fence, and
performs a bounded read-only provider poll. A lost read can be reclaimed after
lease expiry; an old fence cannot commit observations. A successful observation
moves the task to `uploading`; failed/cancelled/unknown are quarantined pending
financial settlement. Neither hold is released or captured. No upstream URLs
or error bodies are persisted. See [polling contract](docs/contracts/polling-v1.md).
The SDK exposes `PollExecutor.run_once`; the automatic worker loop, reserved
claim recovery, verified media upload and settlement are still pending.

### Stage 12 — Reserved claim recovery and media staging (part 1)

The existing recovery CLI now safely reissues expired claimed `reserved`
attempts within deadline, with a fresh fence and outbox message, retaining the
original financial reserves. Uncertain `submitting` attempts still quarantine.
`ai_storage.media.S3MediaStore` stages bounded PNG/MP4 bytes via conditional PUT
and verifies length, MIME and server SHA-256 using HEAD. It does not fetch URLs,
register assets or settle billing. See [media staging contract](docs/contracts/media-staging-v1.md).


### Stage 12 — Fenced media acquisition (part 2)

Migration 0021 adds independent media claims. Control binds uploading attempts to
ready authorized workers with a fresh fence, verifies the successful poll count,
and grants only the pinned API key. The SDK performs read-only bounded acquisition
from adapter-derived paths; Mock implements PNG/MP4 download. Raw provider URLs,
redirects, compressed and oversized responses are not followed/accepted. No media
receipt, asset registration, settlement or automatic runtime yet. See
[media acquisition contract](docs/contracts/media-acquisition-v1.md).

### Stage 12 — Validated media staging and receipts (part 3)

`MediaValidator` decodes PNG via Pillow and the first MP4 video stream via local
FFmpeg/ffprobe. `S3MediaStore.stage_batch` validates the entire bounded batch before
conditional PUTs. `MediaStagingService` derives the target from the current fenced
claim, rechecks it after S3, and records immutable per-output receipts (migration
0022). This is an internal service, not a registered HTTP endpoint or an automatic
worker. Financial settlement, public assets, isolated production decoder runtime,
transport and orphan cleanup remain pending. See [media receipts contract](docs/contracts/media-receipts-v1.md).

### Stage 12 — Successful generation settlement (part 4)

`ai-settle-once` processes immutable current-fence media receipts through a
PostgreSQL-only transaction. Ready assets, completion state, provider reservation
release, capture of the original user hold and `generation.completed` outbox
record commit together. Replays cannot create another capture. Provider balance
freshness is invalidated rather than inventing actual upstream cost. Existing
receipts prevent a new media claim; expired worker leases do not prevent trusted
settlement. See [settlement contract](docs/contracts/settlement-v1.md).
Failure/cancellation release, public download URLs, media transport, automatic
runtime and live infrastructure acceptance remain open.


### Stage 12 — Confirmed failure settlement (part 5)

`ai-settle-once` also settles explicit current-fence failed/cancelled poll
observations for known external tasks with zero results. The same wallet-first
transaction releases the original user hold and provider account reservation,
invalidates balance freshness, and records terminal state/events. Unknown
outcomes, missing observations and contradictory success evidence retain holds.
No automatic upstream refund is inferred. See [settlement contract](docs/contracts/settlement-v1.md).
Public assets, media transport, queued expiry, cancellation requests, automatic
runtime and live infrastructure acceptance remain open.

### Stage 12 — User assets and private downloads (part 6)

Gateway `GET /v1/generations/{generation_id}/assets` lists bounded ready results;
`POST /v1/assets/{asset_id}/download` signs a five-minute private GET URL. Both
require ownership and `generation:read`; incomplete or deleted output is not
exposed. The key is derived from persisted IDs and verified before signing.
Configure the optional `ASSET_DOWNLOAD__*` settings with a separate read-only
credential and a client-reachable HTTPS origin (not an internal MinIO host).
Existing generation history pagination is unchanged. See the
[assets contract](docs/contracts/assets-v1.md) and Postman collection.
Media transport, queued expiry, cancellation requests, automatic runtime and
live infrastructure acceptance remain open.


### Stage 12 — Authenticated binary media handoff (part 7)

Control `POST /internal/v1/attempts/media-stage` accepts an exact, bounded binary
batch bound to a live attempt. `MediaUploadService` preauthorizes before reading,
limits concurrent uploads, and delegates validated S3 staging and durable receipts
to `MediaStagingService`. `MediaExecutor.run_and_stage_once()` connects the worker
without exposing storage credentials. Optional `MEDIA_STAGING__*` configuration
is opened only in Control; Gateway uses separate read-only signing credentials.
Media claim lease is 180 seconds; runtime is still opt-in/manual, no automatic
submit retry. See [media upload contract](docs/contracts/media-upload-v1.md).
