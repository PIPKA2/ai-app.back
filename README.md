# AI App Backend

Stage 01: infrastructure foundation (implementation, acceptance pending). Python 3.12, uv workspace, hybrid DDD monolith +
independent microservices. No live provider integrations or business persistence yet.

## Layout

```text
libs/
  clients/http/           # HTTP client and connection lifecycle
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
      app.py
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

## Verification / limitations

- 15 unit/architecture tests passed on local Python 3.13, including injected
  readiness failure, lifespan cleanup and simulated Redis lease ownership.
- YAML/TOML parsed and shell syntax checked. New distributions installed
  without external dependencies. This is not an infrastructure integration test.
- Stage 00 and 01 acceptance remain open: no network access to resolve uv.lock,
  no Docker engine or target Python 3.12; Ruff/mypy not run. External drivers
  asyncpg, redis, aio-pika and clickhouse-connect are unavailable locally.
- No Alembic migrations, actual database-backed business operations, provider
  workers, credential broker or auth token storage yet. Local bootstrap
  identities are not production ACLs. See ADR 0004 and original implementation
  guide before advancing to stage 02.
