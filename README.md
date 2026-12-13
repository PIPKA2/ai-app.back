# AI App Backend

Stage 00: foundation only. Python 3.12, uv workspace, hybrid DDD monolith +
independent microservices. No provider credentials, external requests or persistence yet.

## Layout

```text
libs/
  clients/http/           # HTTP client and connection lifecycle
  datasources/            # PostgreSQL, Redis, ClickHouse (reserved)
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
  infra/                  # Future background processes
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
uv lock
uv sync --locked --all-packages
uv run --locked pytest
make gateway
```

Run `make control` (8001) and `make mock-upstream` (8002) in separate terminals.
`GET /health/live` checks only process liveness. `docker compose up --build` is a
foundation-only recipe after generating `uv.lock`; `--profile test` also starts
the test upstream. No PostgreSQL/Redis/RabbitMQ yet (stage 01).

## Status / verification

Stage 00 remains partial. Seven local workspace distributions built and installed offline; nine tests passed on Python 3.13. The target Python 3.12, real uv lock/sync, Docker build, Ruff and mypy
remain unverified. Generate and commit a real `uv.lock` before merging. The CI
requires it; do not replace it with a fabricated lockfile. WalletBalance is only
a pure value object; atomic money operations require later migrations and UoW.
