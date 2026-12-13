# AI Generation Platform — Hybrid DDD Architecture v1.3

Дата: 13.12.2026. Статус: предлагаемая архитектура, не реализованный backend.
Базовые документы: SPEC v1.1, Implementation Guide v1.0, Clean Architecture v1.2.
Настоящий документ уточняет границы кода, сервисов и библиотек; не отменяет API, бизнес-инварианты, security и acceptance gates исходной спецификации. Изменения контрактов требуют ADR.

## 1. Архитектурное решение

Monorepo + DDD Modular Monolith + independently deployed microservices + shared Python libraries. Один репозиторий не означает один runtime. Core владеет транзакционным состоянием; provider workers и analytics разворачиваются отдельно. Gateway, control, dispatcher, scheduler, outbox, media — процессы одного core distribution, а не автономные микросервисы. Не создавать распределённый монолит с независимыми сервисами, совместно изменяющими таблицы.

```mermaid
flowchart LR
    C[Client] --> G[Core gateway]
    subgraph CORE[Core: modular monolith]
      G --> M[Bounded contexts and workflows]
      I[Control API] --> M
      D[Dispatcher and scheduler] --> M
      M --> PG[(PostgreSQL)]
      M --> RA[(Redis Auth)]
      M --> RR[(Redis Runtime)]
      PG --> O[Outbox relay]
      W[Media worker] --> M
    end
    O --> MQ[RabbitMQ]
    MQ --> P[Provider workers]
    P --> I
    P --> V[Authorized external APIs]
    MQ --> A[Analytics service]
    A --> CH[(ClickHouse)]
    W --> S3[(Private S3)]
```

## 2. Repository and packaging

```text
ai-generation-platform/
  services/
    core/                 # platform-core distribution
      src/platform_core/
        modules/
          identity/
          billing/
          generation/
          catalog/
          providers/
          credentials/
          assets/
        workflows/        # cross-context application orchestration
          registration/
          generation/
          settlement/
        integration/
          outbox/
          inbox/
        api/
          public/v1/
          admin/v1/
          internal/v1/
          dependencies/
          middleware/
          exceptions/
        bootstrap/
        processes/
          gateway.py
          control.py
          dispatcher.py
          scheduler.py
          outbox.py
          media.py
        config/
      migrations/
      tests/
      Dockerfile
      pyproject.toml
    pika/                 # provider-pika distribution
    pixverse/
    higgsfield/
    mock/                 # provider mock worker
    mock-upstream/        # test-only persistent fake API
    analytics/            # ClickHouse owner
  libs/
    common/
    contracts/
    http/
    postgres/
    redis/
    rabbitmq/
    clickhouse/
    storage/
    security/
    observability/
    provider-sdk/
  deploy/{docker,monitoring}/
  docs/{architecture,adr,contracts,runbooks}/
  tests/{architecture,contract,integration,e2e,failure,load}/
  scripts/
  .github/workflows/
  pyproject.toml
  uv.lock
  compose.yaml
  Makefile
  README.md
```

Each package has `pyproject.toml`, `src/<unique_import_name>/`, tests. Use unique names such as `ai_common`, `ai_contracts`, `ai_http`, `ai_postgres`, `ai_provider_sdk`; avoid stdlib/third-party shadowing. `libs/` is filesystem grouping, not a required Python import prefix. A root uv workspace manages resolution and developer tooling. Only include implemented members; placeholders are not runnable packages. Example root workspace config (requires existing package manifests):

```toml
[tool.uv.workspace]
members = ["services/*", "libs/*"]
```

Example provider dependencies (versions illustrative, not verified lock):

```toml
[project]
name = "provider-pika"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = ["ai-provider-sdk", "ai-http"]

[tool.uv.sources]
ai-provider-sdk = { workspace = true }
ai-http = { workspace = true }
```

Build isolated wheels/images using only declared dependencies and pinned lock. A shared package change triggers tests for affected consumers, not mandatory redeployment of all services. Old protocol-compatible images remain usable. Do not mount repository source in production. Keep root Compose infrastructure/core, independently deploy provider Compose projects on authorized external network. No fixed container_name for replicas.

## 3. Bounded contexts and ownership

| Context | Owns business behavior and storage |
|---|---|
| Identity | UserAccount, roles, scopes, user limits and user API keys; identity.*; user sessions in Redis Auth |
| Billing | Wallet, Hold, PaymentOrder, append-only ledger, price rules and user credit pricing; billing.* (provider cost observations supplied by Providers) |
| Generation | Generation, GenerationAttempt, lifecycle, claim, fencing, deadlines; generation.generations, generation_attempts, generation_events |
| Catalog | CanonicalModel and ProviderModel mapping, versioned capability approval; catalog.* |
| Providers | Provider, ProviderAccount, account model access, account capacity reservation, vendor cost policy; providers.*, generation.account_reservations (physical location kept from SPEC) |
| Credentials | ProviderCredential versions, ServiceIdentity, credential broker, machine credentials; security credential/identity tables, external/service sessions in Redis Auth |
| Assets | Asset ownership, upload intent, media metadata, retention; generation.assets and private S3 objects |
| Integration (technical module) | integration.outbox/inbox, durable publication and deduplication; not a business bounded context |

Audit storage is a technical core concern with permission-scoped writers. No direct writes into another context's tables from its consumers. Central Alembic migrations preserve original schemas and composite FKs. Context boundaries are semantic rather than a requirement for physical databases. Core can use explicit read-only projections spanning schemas for history/reporting; no business writes through those queries.

Inside each context:

```text
modules/generation/
  domain/{aggregates,entities,value_objects}/
  domain/{events,enums,policies,exceptions}.py
  application/{commands,queries,services,ports}/
  application/dto.py
  infrastructure/postgres/{models,repositories,mappers}.py
  facade.py
```

Use a directory only when it contains meaningful implementations; simple contexts may use files instead. Domain uses stdlib and small neutral primitives, no FastAPI, ORM, Pydantic transport DTO, Redis, HTTP. Aggregates enforce transitions. Attempt is a separately persisted entity/aggregate boundary for operational locking; no unbounded attempt collection loaded with every generation. Domain events are internal; integration event DTOs are mapped explicitly and never expose secrets. Application owns use cases, context-specific repository Protocols, queries and domain orchestration. Infrastructure implements those ports and maps SQL rows. Facades expose narrowly scoped application operations/DTOs. API owns versioned HTTP DTOs, dependency providers and exception mappings. Bootstrap is composition root. `workflows/` coordinates multiple context facades within one UoW. No cross-context facade cycles or direct repository imports.

## 4. Shared libraries: what belongs in libs

| Package | Contents | Dependency policy |
|---|---|---|
| ai-common | JSON types, Clock/IdGenerator Protocol, neutral base errors, pagination primitives, correlation context | stdlib, no service/domain dependencies |
| ai-contracts | versioned Pydantic wire DTOs, commands, integration events, manifest, internal REST models, normalized error codes | common + Pydantic; no SDK runtime |
| ai-http | HTTPOptions, HTTPConnection, BaseHTTPClient, typed transport errors | common + HTTPX |
| ai-postgres | engine/session factory, transaction context, declarative base conventions | common + SQLAlchemy/asyncpg; no ORM business tables |
| ai-redis | connection/pool options, generic owner-checked lock and CAS primitives | common + redis-py; no auth business policies |
| ai-rabbitmq | connection, channel, publisher, consumer abstractions and manual ACK primitives | common + aio-pika |
| ai-clickhouse | connection and bounded async query/insert wrapper | common + clickhouse-connect |
| ai-storage | S3 client primitives, streaming, presign | common + S3 SDK |
| ai-security | reviewed encryption/hash/key-provider primitives and redaction helpers | common + cryptography/Argon2; no authorization decisions |
| ai-observability | structured logging, tracing, metrics conventions | common + telemetry packages |
| ai-provider-sdk | ProviderAdapter/AuthAdapter Protocols, ControlClient, lifecycle, registry, claim/report command runner | contracts, http, rabbitmq, observability; never core |

Do not create universal BaseRepository CRUD, global service locator, shared `User`/`Wallet`/`Generation` aggregates, shared business ORM models, shared application services or global provider enum. Repository protocols live in the context that needs them, unless they are truly generic technology contracts. Shared `types.py` contains stable technical primitives, not arbitrary business types. Keep domain types in owner contexts and integration types in versioned contracts. SDK credential DTOs are separate from message DTOs; tokens only on authorized TLS routes and in process memory, never queue payloads. Version compatibility tested across independently deployed consumers.

```text
libs/http/
  pyproject.toml
  src/ai_http/
    __init__.py
    options.py
    connection.py
    client.py
    protocols.py
    exceptions.py
  tests/
libs/contracts/
  pyproject.toml
  src/ai_contracts/
    v1/
      envelope.py
      commands.py
      events.py
      manifest.py
      control.py
      errors.py
  tests/fixtures/
libs/provider-sdk/
  pyproject.toml
  src/ai_provider_sdk/
    protocols.py
    control/{client,auth}.py
    runtime/{runner,registry,consumer,reporting}.py
    exceptions.py
  tests/
```

HTTP connection owns a shared `httpx.AsyncClient` per upstream/process, explicit timeouts and limits, closes on shutdown. BaseHTTPClient maps transport/HTTP errors, not business-specific errors. Do not auto-retry unsafe POST or collapse timeout vs definitive rejection into a single ambiguous exception. Vendor client extends or composes it and implements vendor-specific mapping. No credentials in options repr, raw exceptions, query logs or environment files.

## 5. Dependency direction and DI

```text
api/processes -> bootstrap + workflows + context application
workflows -> context public facades + workflow ports
context application -> own domain + own ports
context infrastructure -> own domain/ports + technical libs
provider worker -> provider SDK + contracts + selected technical libs
analytics -> contracts + rabbitmq + clickhouse + observability
libs -X-> services
```

FastAPI uses typed `Annotated[T, Depends(factory)]`. Resource pools built once in lifespan, explicit constructor injection into application code. A composition root may capture process-local resource holders in dependency closures; app.state is optional lifecycle plumbing, never a service locator in routes. request.state only request context/middleware. No FastAPI dependency in business logic. Non-HTTP entrypoints use same factories and explicit constructor wiring. One AsyncSession per transaction/task, no shared session across coroutines.

Illustrative route (not standalone runnable code):

```python
@router.post("", status_code=202, response_model=GenerationResponse)
async def create_generation(
    payload: GenerationCreate,
    response: Response,
    principal: CurrentUserDep,
    use_case: CreateGenerationDep,
    idempotency_key: IdempotencyKeyDep,
) -> GenerationResponse:
    result = await use_case.execute(payload.to_command(
        user_id=principal.user_id, idempotency_key=idempotency_key,
    ))
    response.headers["Location"] = f"/v1/generations/{result.id}"
    return GenerationResponse.from_result(result)
```

Dependency factory returns the workflow using constructor injection; workflow opens a UoW before SQL mutations. Never commit in post-response dependency teardown.

## 6. Cross-context transactions

Keep shared PostgreSQL database for core. A workflow-scoped `CoreUoW` uses a single AsyncSession and binds only the required transaction-scoped context facades/repositories. It is local to core, never in libs. Facades do not open nested independent sessions or commit; they operate using transaction-bound collaborators. Read-only queries may use independent sessions. Application workflow owns transaction start/end, infrastructure provides concrete UoW. Lock order user/wallet -> generation -> attempt -> account -> reservation/hold; provider-wide quota row order must be documented before adding it. All network I/O outside SQL transaction, including Redis, KMS, RabbitMQ, S3 and vendor calls.

```python
# Conceptual workflow; ports/facades supplied by composition root.
async def execute(self, command: CreateGenerationCommand) -> GenerationResult:
    existing = await self._queries.find_idempotent(command)
    if existing is not None:
        return existing  # query validates normalized request hash
    availability = await self._registry.snapshot()
    async with self._uow_factory() as tx:
        # Lock user/wallet, recheck idempotency and quotas under lock.
        # Existing request wins even if catalog/registry now unavailable.
        result = await tx.create_generation_and_hold(command, availability)
    return result  # commit has succeeded
```

The pseudo-code omits the availability-outage concurrent-idempotency race: production must recheck existing committed keys before returning 503, and normalize/hash the original request independently of current catalog state. `tx.create_generation_and_hold` represents the orchestration in application, not a business method implemented inside infrastructure UoW. Actual implementation calls typed context facades explicitly. No network calls under locks.

Atomic workflows:
- register user + create empty wallet + audit;
- create generation + fixed price snapshot + hold + ledger + outbox;
- dispatch + reserve account capacity/cost + attempt + command outbox;
- verify external terminal + release account reservation exactly once + schedule media or retry/settlement;
- verified S3 output + asset publication + generation completed + capture + ledger + outbox;
- definitive failure/cancel + release user hold + terminal event (unknown external job retains account reservation).

Use unique idempotency keys, one live attempt partial index, shared `settle:<generation_id>` key for capture/release. No duplicate paid submission on ambiguous timeout. Domain rules and SQL invariants both required; repository implements atomic conditional updates, no generic CRUD repository. No saga between billing and generation in MVP.

## 7. Provider microservices

```text
services/pika/
  src/pika_worker/
    config.py
    main.py
    bootstrap.py
    application/{adapter,auth,mapping}.py
    infrastructure/http/{client,dto,errors}.py
    manifest.py
  tests/{unit,contract,integration}/
  docs/vendor-contract.md
  pyproject.toml
  Dockerfile
  compose.yaml
```

Provider-specific DTOs stay private. Small adapter need not invent DDD aggregates where no business state is owned. SDK provides shared runner, not business scheduling. Provider worker cannot import platform_core, connect to core PG/Redis Auth or change wallet/slots. Control API grants only scoped credentials for a verified claim, pinned account/version. Admin authorizes route/pricing and account; use only officially permitted APIs and quota scopes. Adapter declares capability flags; unknown or unsupported APIs are BLOCKED. New service registers with heartbeat and compatible protocol, no gateway restart. Core must not contain `if provider == "pika"`.

Flow: startup service identity -> scoped broker credentials -> consume provider queue -> register/heartbeat -> claim command -> obtain input/credential -> submit/poll/cancel -> authenticated result report to control -> durable commit -> ACK. Worker report via authenticated HTTP proposed for MVP, core outbox emits authoritative events. Add typed poll/cancel/reconciliation result endpoints and input fetch endpoint to internal contract via ADR. No raw bearer, refresh or signed vendor URL in queues. Refresh uses broker-coordinated Redis CAS/lease/intent and provider-specific authorized auth operation; no blind refresh after possible rotation.

## 8. Analytics, media and notifications

Analytics is separate service owning ClickHouse migrations, ingestion and optional private reporting API. No direct PG core business access. It consumes sanitized stable events, ACKs only after insert, deduplicates before aggregation, can replay retained events. Admin gateway calls private reporting API with scoped service auth, or core admin reporting adapter with read-only ClickHouse role as a transitional option; choose one in ADR. Analytics failure must not block core business flows.

Media remains core process because asset metadata and settlement must commit together. S3 external transfer happens outside transaction; deterministic attempt/output key, validate content and allowlist, SSRF protections, private objects. Proposed physical key includes generation AND attempt AND output index; a separate published result mapping prevents stale attempts from overwriting current output. Notifications may become independent service owning delivery/retry state and receiving sanitized events; defer until needed.

## 9. Storage and reliability retained from SPEC

PostgreSQL: authoritative core, encrypted long-lived provider credentials by account/provider; Argon2id user password hashes. Redis Auth: separate noeviction persisted instance, encrypted external tokens, digests for platform user/service tokens, TTL/rotation. Redis Runtime: registry, cache, quotas, not monetary balances/slots. RabbitMQ: at-least-once, durable queues, publisher confirms and mandatory routing; core transactional outbox/inbox, claim/fence, PG due times. ClickHouse: analytics only. S3: media bytes only. KMS external trust root; local runtime-injected infrastructure bootstrap, no application credential files. No tokens in PG, CH, broker, media, logs or files. Fail closed on auth or mandatory quota outages, no global quota bypass. No exactly-once claim about vendor side effects.

## 10. Tests and migration plan

- Architecture tests enforce forbidden imports (`libs -> services`, provider -> core, domain -> frameworks, context -> another context's private internals); check direct and transitive package dependencies.
- Unit tests for domain invariants and workflow with fake ports; contract fixtures across protocol versions; Testcontainers real PG, Redis, MQ, CH, S3. Mock upstream persistent state and failure injection.
- Concurrency: 100 requests/10 affordable holds, duplicate requests/events, 5 dispatchers/3 slots, cancel vs complete, stale fence, lost submit/refresh response, broker outage, Redis loss, CH outage/replay, S3 retry. Verify actual upstream call count and ledger effects.
- Stage 00: workspace, package dependency DAG, core skeleton, architecture checks; stage 01: infra clients and lifecycle; stage 02: migrations and context repos; stages 03–07: identity/billing/SDK/catalog/providers/credentials; stages 08–12: cross-context workflows, queue/state/media and full mock E2E; stages 13–14: independent analytics/admin; 15: authorized real adapters; 16: production review. Original acceptance gates remain in force.
- CI builds each affected package/service, tests downstream consumers and validates wire compatibility. Independent release tags/images; core migration job runs once; expand/contract changes. Hot plug test records unchanged gateway/dispatcher IDs. No untested adapter treated as production-ready.

## 11. Proposed ADRs and unresolved decisions

| ADR | Proposal |
|---|---|
| HY-001 | Monorepo, modular core and independent provider/analytics deployments |
| HY-002 | Context-first DDD inside core, API and process composition separate |
| HY-003 | Shared technical packages and versioned contracts only; no shared business ORM/domain |
| HY-004 | Cross-context local UoW and one authoritative PG, no billing saga |
| HY-005 | Authenticated worker result HTTP; core owns authoritative event publication |
| HY-006 | Preserve SPEC physical `generation.account_reservations`, Providers owns behavior |
| HY-007 | Preserve SPEC typed ClickHouse facts, analytics owns CH migrations and ingestion |
| HY-008 | Provider priority -> utilization -> account priority -> last assigned -> ID; lower numeric priority first; verify health and global quotas |
| HY-009 | Attempt-scoped media object keys plus generation published-result mapping |
| HY-010 | Analytics reporting access: choose private API vs transitional read-only adapter before implementation |

These are proposed refinements; no migrations or remote APIs have been executed. Pricing/payment provider, authorized vendor contracts, retention, RPO/RTO and production identity remain open. No repository was modified. Do not split billing/generation until a separately approved saga design can preserve all current invariants; do not extract context simply because it has a directory.
