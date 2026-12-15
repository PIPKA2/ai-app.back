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


GET /admin/v1/providers — admin only, same keyset pagination. Includes disabled
providers, safe catalog fields only (no config or credentials).
GET /admin/v1/workers — admin only, optional exact provider slug. Returns
observed_at and live Redis lease observations (including unready/draining).
Hard cap 1000 instances; scan limits return unavailable rather than partial
results. This is an eventually observed runtime snapshot, not proof that a
service identity is currently authorized or that a model/account is routable.
No tokens, auth versions or instance credentials. No pagination of the
bounded lease scan.


POST /admin/v1/attempts/{attempt_id}/reconcile requires admin, action
"resume_polling", expected_fence, expected_state_version, evidence_ref (UUID)
and evidence_sha256 (lowercase 64 hex). It records an operator-attested evidence
reference and reopens polling of an existing known remote task only after an
unknown observation. The service does not fetch or independently verify
the operator's evidence. It rejects missing external task IDs, terminal
observations, media receipts, concurrent attempts, stale versions or absent
holds. It increments the fence/version, clears stale claims, emits a committed
generation.processing event and records an audit row atomically. It never
submits new work, changes wallet balances, releases reserves or declares
success/failure. A repeated stale request returns 409 without a second mutation.
Ambiguous submit without known external task ID remains unresolved; use
authorized upstream lookup before any future recovery flow.


GET /admin/v1/queues — admin-only, no-store. Optional provider slug includes
that provider's command queue and dead-letter queue alongside analytics and
quarantine. Returns sampled time, provisioned flag, ready/unacknowledged
counts. A missing queue is provisioned=false and null counts; missing
statistics, disabled monitoring or upstream errors return sanitized 503.
No queue payload, redrive, purge, or arbitrary management path is exposed.
Configure QUEUE_MONITOR__ORIGIN/USERNAME/PASSWORD and optional VHOST (default /)
via trusted runtime injection. Use a dedicated management identity with all
AMQP configure/write/read permissions denied and restricted vhost access.
RabbitMQ management visibility may extend to other queues in that vhost;
isolate the broker management network and avoid privileged identities.
Monitoring never enters Gateway readiness.
