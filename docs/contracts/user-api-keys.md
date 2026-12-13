# User API keys v1

Bearer credentials are either opaque Redis session access tokens or `aik_` prefixed
API keys. API keys are not sessions; they cannot refresh, log out, manage keys or
perform admin actions. Key creation and revocation require an active session.

- POST /v1/me/api-keys: session bearer; JSON `scopes` (nonempty distinct values),
  `expires_in_days` (1–365, default 90). Returns 201 with metadata and `secret`
  once; Cache-Control: no-store. Max 20 unexpired active keys per user.
- DELETE /v1/me/api-keys/{id}: session bearer; 204, repeated owned revocation
  is harmless; unknown/foreign ID returns 404.
- GET /v1/me/balance: session bearer or API key with `billing:read`; returns
  unit, available_balance, reserved_balance and total_balance.
- API keys with `profile:read` can use GET /v1/me. `generation:read` and
  `generation:write` are reserved for future generation routes.
- 401 invalid/expired/revoked key or disabled user; 403 missing scope or
  insufficient role; 409 key limit; 503 persistence unavailable.

Only SHA-256 of random 256-bit keys is persisted; prefix is display metadata.
No key is logged. Session-only dependencies guard administrative routes.
All user IDs derive from authenticated context. User suspension invalidates
access to both sessions and API keys while suspended; password change policy
for API keys is separate from session auth_version rotation.
