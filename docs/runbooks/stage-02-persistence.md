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

Completed: 0001 identity, 0002 wallet, domain mapping, read/lock repositories,
UoW factory, typed dependency and separate migration entrypoint. Offline SQL
and mock tests are not proof PostgreSQL constraints/permissions work.

Pending: 0003–0009 (catalog, provider accounts, security, generation, holds,
ledger, outbox/inbox, cross-context constraints), real PG integration and
credential encryption. Stage 02 acceptance remains open; stage 03 should not
be marked started until the schema gate is satisfied.
