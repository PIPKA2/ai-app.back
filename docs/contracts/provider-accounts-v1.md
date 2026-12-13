# Provider account administration v1

Gateway only; all operations require an active administrator's user session.
API keys cannot access these routes. Never log credential request bodies. A
provider and its catalog routes must already exist; this API does not discover
or approve models automatically.

| Method | Path | Success |
|---|---|---|
| POST | `/admin/v1/providers/{provider}/accounts` | 201 |
| GET | `/admin/v1/providers/{provider}/accounts` | 200 |
| POST | `/admin/v1/provider-accounts/{account_id}/credentials/rotate` | 200 |
| PATCH | `/admin/v1/provider-accounts/{account_id}/status` | 204 |
| PUT | `/admin/v1/provider-accounts/{account_id}/models/{provider_model_id}` | 204 |

Create accepts `label` (1–128 characters; not a login or secret),
`max_concurrent_tasks` (1–100), and `credential`. The credential object accepts
exactly one auth field set: `auth_type=password` with `username` and `password`,
`auth_type=api_key` with `api_key`, or `auth_type=client_credentials` with
`client_id` and `client_secret`. Inputs are SecretStr values; only encrypted
AES-256-GCM envelopes are passed to persistence. Accounts start pending.
A repeated creation with the same provider and label conflicts (409); do not
blindly retry credential rotation after an ambiguous response.

List uses UUID cursor `after` and `limit` (1–100, default 50). Responses expose
only account metadata and capacity/balance snapshots, not credential fields.
Rotate accepts the credential object directly, returns the new version, and
marks the previous version retiring in the same transaction as the encrypted
insert and audit. Competing rotations use the locked account and re-check the
version before insertion; conflicts return 409. Existing active/invalid accounts
return to pending on rotation. Disabled/draining accounts stay disabled/draining.
Old credential versions are retained for future fenced attempt reconciliation;
retirement does not authorize any worker to decrypt them.

Status accepts `{"status":"disabled"}`, `pending`, or `draining` only. The admin
cannot bypass the future verified health-check activation flow. Model access
accepts `{"enabled":true}` or `false`; the route must belong to the same provider.
The join table has composite foreign keys and a unique account/route pair.
All writes and audit records share a transaction; administrator identity and
session auth version are rechecked against PostgreSQL under lock. No hard delete.

Errors are sanitized: 401/403 authorization, 404 missing provider/account/route,
409 conflict, 422 invalid field set/status, 503 backend or encryption unavailable.
The normal `open_resources()` currently does not configure a production KEK
provider. Creation and rotation fail closed until a `KeyEncryptionProvider` is
injected via `Resources.credential_keys` in the resource factory. The local
provider in `services/credentials.py` is for tests/development with externally
injected key material only. No master keys, credentials, or tokens belong in Git.
Production KMS, scoped broker delivery, refresh rotation, verified health checks
and attempt-bound account selection remain subsequent work.

Acceptance: `pytest tests/test_provider_admin.py tests/test_provider_credentials.py
 tests/test_queries.py tests/test_registry.py`. The collection uses placeholder
credentials and requires disposable migrated infrastructure and injected KEK.
It must not be run against a real provider account or persist secret values.
