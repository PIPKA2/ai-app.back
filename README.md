# AI App Backend

Stage 00: foundation, not an operational generation platform. Python 3.12 target,
uv workspace, DDD modular core + separately deployable microservices. No provider
credentials, real vendor requests, authentication or persistence yet.

## Local development

```sh
uv python install 3.12
uv lock
uv sync --locked --all-packages
uv run --locked pytest
make gateway
```

Run `make control` (8001) and `make mock-upstream` (8002) in separate terminals.
`GET /health/live` is only process liveness, not business readiness. The mock
upstream currently exposes health only; persistent job simulation is stage 05.

## Layout

- `services/core`: transactional owner of identity/billing/generation/etc.; separate gateway and control entrypoints.
- `services/mock-upstream`: isolated test service, currently health only.
- `libs/common`, `contracts`, `http`, `provider-sdk`: independent workspace packages.
- Other infrastructure libs and services added when their implementation begins.
- `docs/architecture`: source specs and approved/requested design notes.

No imports from services into libs or across services. No FastAPI in domain.
Permanent provider credentials: encrypted PostgreSQL; issued tokens: Redis Auth only.
WalletBalance is a pure value object, NOT an atomic durable wallet service. Financial
correctness requires the database, ledger, holds, and UoW in later stages.

## Development status

Stage 00 partial: skeleton, typed DI, initial shared packages and unit tests.
Stage 01: infrastructure and lifecycle; stage 02: PostgreSQL migrations/UoW.
See source guides. CI is configured to require a real `uv.lock` and runs lint,
typing and tests. Generate and commit the lock if absent before merging.

## Verification of the first local commit

Six tests passed using the available Python 3.13 and preinstalled dependencies.
Python 3.12, uv lock/sync, lint and type checking remain unverified: the build
environment could not reach PyPI and had no cached dependencies or Python 3.12.
Do not treat this commit as completion of stage 00 acceptance.
