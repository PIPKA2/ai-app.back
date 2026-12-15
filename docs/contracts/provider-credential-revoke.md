# Provider credential administration

GET /admin/v1/provider-accounts/{account_id}/credentials returns only
credential IDs, versions, auth type/status and creation/expiry timestamps,
descending version pagination with optional before and limit 1..100.
POST /admin/v1/provider-accounts/{account_id}/credentials/{credential_id}/revoke
returns 204 for a completed or previously completed local revocation.
Both require an active admin session and have no-store responses.

An account must already be disabled, have zero active_tasks and no held
reservations. Otherwise 409. Unknown account or mismatched credential ID
returns 404. A successful mutation marks the exact local credential revoked,
records an audit entry, and enqueues the exact version's durable Redis session
revocation if applicable. It never returns ciphertext or tokens and does not
claim to revoke a key at the external vendor. Revoke upstream via authorized
provider controls if required. No automatic replacement or new paid requests.


Operational drain rule: account status DRAINING blocks new dispatch while
preserving existing job credentials and sessions. PENDING and DISABLED reject
with 409 while active tasks or held reservations exist. Provider disable
likewise rejects while the provider has held reservations. Drain the
individual accounts before disabling the provider; do not force terminal
state or release reservations to bypass these guards.
