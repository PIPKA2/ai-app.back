# Media acquisition v1 — fenced, bounded read-only transfer

Control-only, service bearer token. `POST /internal/v1/attempts/media-claim` accepts
`instance_id`. Returns `{ "claim": null }` if no eligible task exists, otherwise
`generation_id`, `attempt_id`, `account_id`, `instance_id`, `fence`,
`external_task_id`, and `result_count` (1–16). Result count is read from the
successful immutable poll observation, not provided by the caller. No raw result
URLs are sent to Control or stored in PostgreSQL. Generation and attempt must
both be `uploading`. Selection locks the generation (`SKIP LOCKED`) before the
attempt, matches provider, service identity, manifest, credentials, both held
reserves and existing external task, and checks lease expiry. Acquisition sets
`media_claimed_at`, increases fence and leases the attempt for 60 seconds. Loss
of a response can be recovered by another claim after expiry. Redis/DB errors
fail closed; mismatched or draining live instances get 409. No status/financial
transition takes place on acquisition.

`POST /internal/v1/attempts/media-credentials` accepts attempt_id, instance_id,
fence; returns only the pinned account's API key and credential version with
`Cache-Control: no-store`. It checks media phase, current fenced binding,
manifest, successful observation, account, both held reserves, live service
identity and Redis lease. Draining or unready workers cannot obtain new media
grants. Passwords and OAuth credentials are not issued. No endpoints are added
to public Gateway. Use a production TLS private Control network.

`MediaExecutor.run_once()` uses this claim, obtains the minimal grant, polls the
existing external task and requires `succeeded` and the same result count. It
never forwards provider result URLs to a downloader. `MediaProviderAdapter`
resolves the trusted task ID and output index using its own adapter contract.
Mock supports output index 0 at `/v1/jobs/{uuid}/result`. `BaseHTTPClient.download`
accepts only simple origin-relative paths (no arbitrary absolute URLs, query,
percent encoding, traversal or fragments), disables redirects even when the
client defaults to them, requires HTTP 200, identity encoding, allowed media type,
no Content-Range, and checks actual stream size and declared Content-Length.
The single batch memory limit is 64 MiB, each download timeout 15 s, executor
budget 50 s. The executor rechecks readiness and the instance binding before
and after upstream I/O. Its result is an in-memory MediaBatch, not a durable
receipt. No upstream write or repeated submit is performed. Missing/changed
results fail closed; both holds remain. The configured origin must be trusted
and production clients must use TLS and egress restrictions. This is not a
fetcher for arbitrary signed CDN URLs; separate per-provider origin policies and
DNS/network controls will be required for those adapters.

Stage 12 remains partial. Full PNG/MP4 decode validation, fenced S3 transfer
and immutable verified media receipt, asset creation, billing settlement,
customer download links, production orchestration are deliberately not enabled.
Mock HTTP tests use in-process ASGI and substituted Control repositories; they
do not prove live PostgreSQL/Redis/S3 operation. An opt-in integration test
covers concurrent claims and expiry/reclaim on a migrated PostgreSQL.
