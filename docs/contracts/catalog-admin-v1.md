# Catalog administration v1

Admin user session only (not API key). Every write rechecks role, status and auth version under a PostgreSQL row lock, and commits its audit row in the same transaction. New providers, canonical models and approved routes are disabled by default. The worker registry does not approve anything.

| Method | Path | JSON |
|---|---|---|
| POST | `/admin/v1/catalog/provider` | `{"slug":"mock","display_name":"Mock"}` |
| POST | `/admin/v1/catalog/model` | `{"slug":"example-video","display_name":"Example video"}` |
| PATCH | `/admin/v1/catalog/{resource}/{resource_id}` | `{"enabled":true}` (`resource` provider/model/route) |
| GET | `/admin/v1/catalog/providers/{provider_id}/manifests/{manifest_version}` | — |
| POST | `/admin/v1/catalog/routes/approve` | provider_id, model_id, manifest_version, external_model_id, operation |
| POST | `/admin/v1/catalog/models/{model_id}/prices` | `{"operation":"text-to-video","credits":30}` |

Approval copies the input/output schemas and support flags from an immutable registered manifest, never from the administrator request. Only text operations are supported for admission; unsupported schemas remain filtered out of public catalog/quote. A route is pinned to its manifest version. New manifest versions create distinct route IDs; duplicate approval of the same provider/external-model/operation/version is a conflict. Enable the new route, provision account access and drain the old route explicitly. Existing generation snapshots remain unchanged. Downgrade 0018 refuses to collapse multiple route versions. Price publication uses the database clock after locking the model; closes the sole open window and inserts a new version atomically, or returns the existing version when the current credits match. Future/overlapping open windows cause 409, not silent overwrite. Prices already quoted on admitted generations are unchanged. No scheduled price windows through this API.

## Mock-only provisioning order

1. Create `mock` provider and canonical model(s) using the admin API. Create a service identity via the existing service admin API. Register a worker with mock manifest v2, initially not ready.
2. Approve `mock-text-to-image` / `mock-text-to-video` with their matching operation and manifest version 2. Publish a fixed credit price per model and operation; explicitly enable provider, model and route.
3. Create a test-only account with an encrypted fixture API key, link the approved route. Account remains `pending` until a trusted health check is implemented. Do not manually set production account state or seed secrets.
4. Dispatcher, account health activation, and claims remain necessary to execute the full pipeline. Test the mock directly using the HTTP adapter; it is synthetic, not a billable real provider.

Errors: 401/403 authentication/authorization, 404 missing IDs or manifest, 409 conflicting records/windows, 422 invalid inputs, 503 persistence failure. No secret fields in outputs. SQL-only writes are not proof of live PostgreSQL acceptance.
