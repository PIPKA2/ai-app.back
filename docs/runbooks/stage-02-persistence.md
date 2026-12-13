# Stage 02 — persistence, partial delivery

Prerequisites: finish stage 00/01 acceptance on an authorized local dev stack,
with Python 3.12, a resolved uv.lock, Docker, and runtime bootstrap credentials.
Do not apply against production. The supplied revisions assume roles
`ai_migration`, `ai_core` created by the existing PostgreSQL init script.

```sh
make migration-sql
make infra-up
make migrate
make api-up
```

Inspect schema using the migration role in the disposable environment. Verify
case-insensitive unique email, FK enforcement, nonnegative wallet balances,
unique wallet per user/unit and nonnegative limits. Verify `ai_core` cannot
create tables, delete audit rows or update audit rows. Test rollback and
concurrent wallet operations against real PostgreSQL in later gates, not SQLite.
`alembic downgrade` here drops data; do not use for normal production rollback.

Delivered: revisions 0001–0010 covering identity, wallet, catalog, providers,
security, generation, holds/ledger, outbox/inbox, operational accounting facts, subscriptions and asset metadata.
Composite constraints bind attempts to the same model/operation/provider and
credential account, assets to the owner, and holds/ledger to the wallet owner.
Identity/wallet, provider/catalog and subscription ORM models, read/lock repositories, UoW factory, typed dependency
and separate migration entrypoint remain. Offline upgrade/downgrade SQL and mock
tests are not proof PostgreSQL constraints/permissions work.

Pending: remaining ORM models/repositories, real PG integration, auxiliary
notification/retention policy, and credential encryption. Stage 02 acceptance remains open; stage 03 code may be prepared in parallel,
but neither stage may be accepted before the real schema gate is satisfied.

Storage and telemetry foundation: `make storage-init` creates the local private
media bucket; `make clickhouse-migrate` applies generation/worker event DDL.
See ADR 0007 for ownership and remaining work.
