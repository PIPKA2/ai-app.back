# Stage 03 — identity, part 1

## Public API

Gateway only. Register accepts email and password (12–256 characters); it creates
an active `user` with zero credits and a registration audit event in one PG
transaction. The unique lower(email) index handles concurrent registration.
Login uses a bounded Argon2id CPU pool and a dummy verifier for missing users.
Auth endpoints return a normalized error envelope; tokens are returned only in
non-cacheable response bodies. Do not log request bodies or Authorization headers.

Login/refresh issue independent 32-byte random tokens, encoded URL-safe without
padding. Send `Authorization: Bearer <access_token>` to `/v1/me` and `/v1/auth/logout`.
Refresh requires `{"refresh_token": "..."}`. The client must serialize refresh requests
(single-flight). Never automatically retry refresh after a timeout: log in again.

## Redis Auth

Standalone Redis, dedicated `noeviction` instance. Lua scripts use multi-key
atomicity and dynamic key access; Redis Cluster is not supported by this design.
Use an isolated Auth instance and TLS/ACL in production. Only SHA-256 digests of
high-entropy user tokens are persisted. Provider tokens use a different key
namespace and their own encrypted storage, not this user-session implementation.

- `auth:v1:user:session:<uuid>`: user ID, auth version, current token digests.
- `auth:v1:user:access:<digest>` and `refresh:<digest>`: session ID.
- `auth:v1:user:consumed:<digest>`: consumed-refresh replay marker until family expiry.
- Fixed-window login/register rate counters: 30 per IP and 10 per email per minute;
  refresh: 30 per IP per minute. Values are provisional. Hashing low-entropy
  identifiers reduces incidental exposure but is not anonymization.

Default access TTL 15 minutes, refresh TTL 30 days, absolute family lifetime
90 days. A refresh replaces both tokens, never extends the absolute lifetime,
and invalidates the old access token. Reuse of any consumed refresh revokes the
whole session including a concurrently issued pair. Logout deletes current
access/refresh indexes and the session. Expired/revoked sessions cannot authorize.
Every authenticated request reads current user status/role/auth_version from PG;
future password/status-changing transactions must increment auth_version so
reactivation cannot resurrect old sessions. Redis and database failures fail
closed, with 503 rather than accepting stale session state. An unsuccessful
refresh after rotation (including PG failure) requires login again.

## Acceptance still open

Run the actual migrations against PostgreSQL using the migration role. Start the
dedicated Redis Auth instance, then set `TEST_REDIS_AUTH_URL` via the trusted
runtime environment and run `uv run pytest tests/test_identity_redis_integration.py`.
The opt-in test checks Lua issue/resolve/rotate/logout and concurrent replay on
real Redis. Unit/API tests do not prove actual Redis or PG semantics. Test
restart/recovery, expiration, role changes, password invalidation, rate limiting,
production load, ingress proxy configuration and database failures before release.
User API keys, scoped RBAC dependencies, service identities, admin suspension and
password-change endpoints, complete session audit, cross-tenant generation/asset
checks and integration acceptance are not yet implemented. Argon2 parameters,
limits and TTLs are initial defaults pending load tests and policy confirmation.
