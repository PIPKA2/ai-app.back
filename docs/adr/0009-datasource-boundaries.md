# ADR 0009 — Storage-specific adapters and compact API layout

Status: accepted; supersedes the directory conventions of ADR 0008.

- Remove the empty `src/domain` package. Business invariants remain in local
  `types/dataclasses`, `types/enums`, and `services`; DDD does not require a
  folder named domain.
- Common FastAPI dependency providers live in `src/dependencies.py`. Feature
  dependency aliases stay in `routes/<feature>/dependencies.py`. No state-based
  resource lookup; the app factory continues binding the lifespan resource scope.
- Move SQLAlchemy models and repositories to `datasources/postgresql/models`
  and `datasources/postgresql/repositories`. Redis session repositories live
  in `datasources/redis/repositories`; Redis uses no SQLAlchemy models. Its Lua
  operations live in `datasources/redis/scripts.py`. Shared technical connections
  remain in `libs/datasources`. ClickHouse belongs to the telemetry owner and
  will receive analogous storage-specific adapters when ingestion is implemented.
  Do not create empty packages for symmetry.
- Consolidate immutable API defaults and error mappings into `config/constants.py`.
  Keep runtime resources in lifespan and secret configuration in validated settings.
  Lua scripts are persistence implementation, not configuration defaults.
- Update imports, packaging, tests and Alembic metadata registration together.
  No changes to SQL migration revisions, wire contracts, token TTLs or credentials.
