# AI App Backend

Stage 02 (partial): reference-style refactor + Identity/Wallet persistence foundation. Python 3.12, uv workspace, hybrid DDD monolith +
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
    pixverse/             # Reserved; not implemented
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
revisions are `0001` (identity accounts, API keys, limits, auth audit) and
`0002` (wallets). Run `make migration-sql` to inspect generated SQL before
applying it. Migrations are immutable snapshots, not imports of current ORM
models. See [stage 02 runbook](docs/runbooks/stage-02-persistence.md).

## Verification / limitations

- 23 unit/architecture/offline migration tests passed on Python 3.13; repository
  and UoW tests use mocks, not PostgreSQL. Actual DDL application is unverified.
- Workspace package installation used local build tools and existing dependencies;
  uv lock cannot resolve Alembic from its offline cache. No fabricated lockfile.
- Stages 00 and 01 acceptance remain open: Docker, target Python 3.12, Ruff/mypy,
  actual driver connectivity, persistence and network isolation not verified.
- Stage 02 is partial: migrations 0003–0009, remaining ORM models/repositories,
  database integration tests, and credential encryption are not implemented.
  No register/login, ledger mutations, generation execution or real vendor
  integrations yet. No changes were pushed to GitHub: access was restored, but the target
  repository is public and the project requires private visibility.

## PixVerse discovery (stage 15 preparation)

The [vendor contract](services/providers/pixverse/vendor-contract.md) maps the
legacy client to documented Platform v2 capabilities. The independent workspace
package contains endpoint and status enums only; no vendor execution is enabled.
