# Billing v1 (Stage 04)

All quantities are integer internal CREDIT units; no currency conversion or PSP
integration is implied. PostgreSQL owns balances and ledger entries. The combined
available + reserved credit balance is limited to signed bigint range. A wallet
row is locked before its generation and hold. No external network calls in the UoW.

* `GET /v1/me/balance`: bearer session or `billing:read` API key; existing response.
* `GET /v1/me/transactions?limit=50&before_at=...&before_id=...`: same permission.
  Both cursor components must be provided together; timestamp must have timezone.
  Descending `(created_at,id)` keyset pagination, maximum 100 entries, next_cursor
  is null on final page. The response includes entry ID/type, signed deltas,
  after-balances, generation ID and timestamp. No admin reason or operation key.
* `POST /admin/v1/users/{user_id}/adjustments`: admin bearer session only; required
  `Idempotency-Key` (1–128 visible ASCII characters), JSON `{amount, reason}`.
  Amount is a nonzero signed integer, reason 1–500 trimmed characters. Positive
  adds credits; negative cannot spend reserved credits. Replays by the same actor
  and key return original ledger entry; changed target, amount or reason conflicts.
  Audit and ledger metadata are committed with the balance. A concurrent key
  collision may return 409; retry the original payload to retrieve its result.
  Do not include personal data, passwords or tokens in the reason or key.
* Errors: 409 INSUFFICIENT_CREDITS / BILLING_CONFLICT, 422 INVALID_BILLING_OPERATION
  or VALIDATION_ERROR, 503 BILLING_UNAVAILABLE; existing auth 401/403 and 404.

Internal `WalletService(transaction=...)` methods never commit: `reserve` uses
persisted `quoted_price` and `hold:<generation_id>`; `capture` and `release` share
`settle:<generation_id>`. Capture only after completed and ready output; release
only after failed/cancelled/expired with no ready output. Unknown/cancel pending
retain hold. The future generation use case must lock wallet before inserting or
transitioning generation and include state, media metadata, hold, ledger and outbox
in the same transaction. No public endpoint for direct reserve/capture/release.
Existing ready output on a failed generation is deliberately a conflict requiring
reconciliation. Partial capture and PSP credit/refund are not implemented yet.

## Acceptance

`uv run pytest tests/test_billing.py` exercises financial orchestration with mocked
repositories. `TEST_BILLING_DATABASE_URL=... uv run pytest
 tests/test_billing_postgresql_integration.py` requires a migrated disposable
PostgreSQL database and an asyncpg URL with core privileges. It writes unique test
fixtures, tests 100 parallel reservations against ten available slots, replay,
ledger sums and rollback. Do not run against production or a shared database.
