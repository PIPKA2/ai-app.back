# Service identity and registry API v1

Status: implementation available, infrastructure acceptance pending. Control is a
private TLS-only ingress. Gateway never mounts `/internal/v1/*`. Do not log
request/response bodies for exchange, refresh, provisioning, or rotation.

| Method | Path | Authentication | Success |
|---|---|---|---|
| POST | `/admin/v1/providers/{provider}/services` | active administrator user session | 201 |
| POST | `/admin/v1/services/{service_id}/rotate` | active administrator user session | 200 |
| PATCH | `/admin/v1/services/{service_id}` | active administrator user session | 204 |
| POST | `/internal/v1/auth/exchange` | service UUID + bootstrap secret in body | 200 |
| POST | `/internal/v1/auth/refresh` | service refresh token in body | 200 |
| POST | `/internal/v1/registry/register` | service access bearer | 200 |
| POST | `/internal/v1/registry/heartbeat` | service access bearer | 200 |
| POST | `/internal/v1/registry/unregister` | service access bearer | 204 |

## Provisioning

A provider draft must already exist. Provision with `{"name":"worker-01"}`.
An administrator must authenticate with a user session (not an API key). The
service generates 32 random bytes, encodes them as a 43-character URL-safe
bootstrap secret and hashes it using Argon2id before persistence. The response
contains `service_id`, `provider`, `auth_version`, and `bootstrap_secret` once.
Do not save the response to files or collection variables; inject the secret
through an authorized launcher or secret manager into the worker process.
Duplicate names within the same provider yield 409; a lost response requires
explicit rotation, not blindly retrying provisioning. Rotation generates a new
secret and increments `auth_version`; PATCH accepts `{"enabled":false}` or
`{"enabled":true}`. Audit and updates share one transaction. Re-enabling also
increments `auth_version`, so disabled sessions cannot come back to life.

## Session and registry

Exchange accepts `{"service_id":"<uuid>","bootstrap_secret":"<secret>"}`.
Refresh accepts `{"refresh_token":"<svr_...>"}`. Both return
`access_token`, `refresh_token`, `token_type`, `expires_in`, `refresh_expires_in`.
Access TTL 300s, refresh TTL 3600s, absolute family TTL 28800s. Redis Auth holds
only digests in `auth:v1:service:`; prefixes `svc_` and `svr_` separate service
access/refresh from all user keys. Atomic rotation consumes old refresh and
revokes the family on replay. On every authenticated request PG service identity
and `auth_version` are re-read; outages fail closed. Exchange/refresh are rate
limited; large deployments must tune ingress rate limits and configure trusted
proxy handling. Workload identity and production Redis ACL/TLS are not yet wired.

Registration accepts `instance_id`, `adapter_version`, `manifest`, `ready`.
Manifest provider must match the verified service identity. Discovery is immutable;
registration never enables routes or changes prices. Use a unique instance ID per
process. Heartbeat accepts `instance_id`, `ready`, `draining`; unregister accepts
`instance_id`. Lease TTL 30s, heartbeat interval 10s. Service ID and auth version
fence mutations. After rotation, register with a new instance ID. Expiry or conflict
returns 409. A worker must not advertise ready before its actual consumer is ready.
At present the consumer and heartbeat loop are not implemented; use `ready:false`
for manual contract tests. The future dispatcher must re-check live PG service,
provider, route, account and lease auth version before reservation; a Redis lease
by itself is not authorization. Existing stale leases expire within 30s.

Errors: sanitized `error.code`, `error.message`, `error.request_id`; 401 invalid
service session or bootstrap, 403 forbidden, 404 missing admin resource, 409
conflict/expired lease, 422 validation, 429 rate limit, 503 backend unavailable.
Secret-returning responses use `Cache-Control: no-store` and `Pragma: no-cache`.

## Acceptance

Run `pytest tests/test_service_auth.py tests/test_registry.py` for mocked HTTP,
password hashing, session digest and ownership tests. Set `TEST_SERVICE_REDIS_URL`
to a disposable Redis Auth instance for `pytest tests/test_service_auth_redis_integration.py`.
Apply migration 0016 to disposable PG before attempting live exchange. Collection
`control-registry-v1.postman_collection.json` contains placeholder request inputs;
never persist or sync real credentials. A real PG/Redis run remains required.

Credential Broker is not exposed yet: assigned service+worker instance and fenced
attempt claims, KMS integration, per-purpose token access and broker ACL are next.
External account permanent secrets remain encrypted PG envelopes; provider access
and refresh values belong to Redis Auth only. No worker receives unrestricted
access to either database.
