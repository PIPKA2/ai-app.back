# AI App Backend

Stage 02 (partial): ten migration revisions + provider/subscription persistence,
Redis token and media/analytics foundations. Python 3.12, uv workspace, hybrid DDD monolith +
independent microservices. No live provider integrations or business mutation endpoints yet.

## Layout

```text
libs/
  config/options/         # BSettings, BOptions, validated shared configuration
  clients/http/           # HTTPConnection and BaseHTTPClient
  datasources/            # PostgreSQL, Redis, ClickHouse connections
  errors/                 # Safe shared exceptions
  tools/                  # Technical protocols/helpers
  types/                  # IDs, schemas, versioned DTOs, wire enums
services/
  api/
    src/
      cli/
      config/
      handlers/
      middleware/
      routes/
      domain/
      models/
      repositories/
      uow.py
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

## Local development

```sh
uv python install 3.12
uv lock --python 3.12
uv sync --locked --all-packages
uv run --locked pytest
```

Follow [local infrastructure runbook](docs/runbooks/local-infrastructure.md)
for trusted runtime bootstrap and `make infra-up`, `make api-up`,
`make infra-smoke`. No `.env` with secrets. Both API roles use shared pools
through lifespan; `/health/live` is process-only, `/health/ready` checks
PostgreSQL and both Redis instances. ClickHouse is outside the critical path.

## Persistence (stage 02, partial)

`make migrate` runs Alembic as the migration role, not the API role. The first
revisions `0001`–`0010` cover identity, wallets, catalog, providers, security,
generation, holds/ledger, integration, operational cost/refund facts,
subscriptions and output metadata. Run `make migration-sql` to inspect generated SQL before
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

## Verification / limitations

- 38 unit/architecture/offline migration tests passed on Python 3.13; repository
  and UoW tests use mocks, not PostgreSQL. Actual DDL application is unverified.
- Workspace package installation used local build tools and existing dependencies;
  uv lock cannot resolve Alembic from its offline cache. No fabricated lockfile.
- Stages 00 and 01 acceptance remain open: Docker, target Python 3.12, Ruff/mypy,
  actual driver connectivity, persistence and network isolation not verified.
- Stage 02 is partial: remaining ORM models/repositories,
  database integration tests, and credential encryption are not implemented.
  No register/login, ledger mutations, generation execution or real vendor
  integrations yet. GitHub publication is explicitly authorized even with public visibility,
  but the integration returned HTTP 403 on the first write. Direct git transport
  also failed DNS resolution. No remote commit was confirmed.

## PixVerse discovery (stage 15 preparation)

The [vendor contract](services/providers/pixverse/vendor-contract.md) records the
operator-supplied private API paths. All 14 routes are in versioned JSON, loaded
through a typed registry shared by provider workers. The separate capability
manifest contains no unverified model IDs. No vendor execution is enabled.
See [ADR 0006](docs/adr/0006-provider-endpoint-config.md).
