# Admin support read API v1

GET /admin/v1/users — admin only. Optional exact user_id and case-insensitive
exact email. Returns only ID, email, role, status and creation time.

GET /admin/v1/users/{user_id}/wallet — admin only. CREDIT wallet snapshot and
a bounded ledger page (including actor ID, no arbitrary reason or operation
key). 404 if no wallet. Read-only repeatable read, no locking or mutation.

GET /admin/v1/generations — support or admin user session. Optional exact
generation_id, user_id, status. Explicit metadata allowlist; no prompt, request
payload/hash, raw vendor errors, credentials or signed URLs. requested_provider_id
is not evidence of the actual assigned provider.

All endpoints use limit 1..100 (default 50), both before_at (aware timestamp)
and before_id (UUID) or neither, descending keyset order. next_cursor=null
when exhausted. No total count, no OFFSET, no arbitrary search SQL. All
responses no-store. User API keys and service credentials are not accepted.
Support cannot use financial adjustment or provider credential endpoints.
Database failures return sanitized 503. Existing admin mutation contracts
remain unchanged. The read endpoints are on the Gateway only.
