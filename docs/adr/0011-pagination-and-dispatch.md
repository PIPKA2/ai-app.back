# ADR 0011 — Keep keyset pagination and separate dispatch costs

Accepted 2026-12-14.

## Pagination

Keep existing bounded keyset contracts (`before_at`, `before_id`, `limit` and `next_cursor`) for ledger and generation history. Both use owner-filtered `(created_at DESC, id DESC)` indexes. A UUID-only cursor is used for bounded administrative lists where that is the existing stable ordering. Do not introduce OFFSET or COUNT on the history hot path. A cursor is not authorization; owner filters are mandatory. A stable ordering is not a repeatable-read snapshot across requests.

Reviewed FastAPI Pagination 0.16 series and sqlakeyset async API:
- https://pypi.org/project/fastapi-pagination/0.16.2/
- https://github.com/uriyyo/fastapi-pagination/blob/main/fastapi_pagination/ext/sqlalchemy.py
- https://sqlakeyset.readthedocs.io/en/latest/api.html

Use fastapi-pagination with SQLAlchemy `apaginate` for a future bounded page-number admin UI if needed; cursor helpers use sqlakeyset. No new runtime dependency or response-contract change now. The existing admin price publication endpoint `POST /admin/v1/catalog/models/{model_id}/prices` changes the current user credit price transactionally; previously admitted snapshots are unaffected.

## Dispatcher part 1

Migration 0019 adds explicit per-provider concurrent reservation caps and fixed per-route upstream cost in its own unit. These are independent of user credits. No policies are seeded. No missing policy, unknown/stale balance, unknown health, non-API-key credential, or unimplemented rate limit is treated as unlimited. Initial freshness threshold is 120 seconds. Only empty provider config and account rate limits are admitted until the corresponding policies can be interpreted. This is deliberately restrictive, not support for every provider configuration.

Read due jobs and exact quoted route IDs/digests; check live authorized Redis leases outside the transaction. A lease is a hint, not an attempt claim. Re-lock generation, provider, route/policy, and account; use SKIP LOCKED for generation/provider/account. Provider lock serializes held-count checks. Account row lock serializes cost/slot reservation and credential rotation. One transaction creates attempt, reservation, state transition, event and two outbox entries. No wallet mutation or current price lookup. No external call. Commands contain job payload and IDs, not secrets. No publisher or consumer starts automatically. If no eligible candidate is available, defer by 10 seconds. An expired job needs the future deadline/settlement scheduler. No automatic release on lost lease.

Current entrypoint `ai-dispatch-once` is an explicit operator command, not a running scheduler. It processes at most 20 queued generations (first attempts only). Do not run against production until policy administration, trusted account health checks, durable claim, expiry/recovery, rate limits and transport are implemented. No real upstream requests were made. Live PostgreSQL concurrency is opt-in via `TEST_BILLING_DATABASE_URL` on a disposable migrated database.
