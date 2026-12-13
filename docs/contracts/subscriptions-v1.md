# Subscriptions v1 — manual entitlements

PostgreSQL is authoritative. Plans are immutable versions; `enabled` controls
availability for new grants, not existing entitlements. Plan `entitlements` is
public catalog metadata: no secrets or internal pricing data. Only approved plans
are created by a migration/admin provisioning process (no public plan mutation).

| Method and path | Authorization |
| --- | --- |
| GET /v1/subscriptions/plans?after=&limit= | Public, enabled plans, UUID cursor |
| GET /v1/me/subscription | User session or `billing:read` API key |
| POST /admin/v1/users/{user_id}/subscriptions/grant | Admin user session |
| POST /admin/v1/users/{user_id}/subscriptions/{subscription_id}/revoke | Admin user session |

Grant body: `plan_id` (UUID), `period_end` (timezone-aware datetime in the future,
maximum 366 days), `reason` (1–500 characters). Revoke body: `reason`. Both
mutation routes require `Idempotency-Key` (1–128 visible ASCII characters). Return
200 with the subscription state; same actor/key/parameters replays the existing
subscription (current state); changed parameters return 409. User row locks and
unique indexes serialize grants. Status transitions and audit event append are
atomic. Revocation applies only to currently entitled manual subscriptions, not
external PSP subscriptions. No credits are added or charged by these endpoints.

`entitled` is evaluated against the current UTC time, not just the stored status.
The current endpoint returns null if there is no trialing/active/past-due row.
Expired manual rows are marked expired during the next grant. The periodic expiry
job, external payment reconciliation, paid renewals, refunds and generation
entitlement enforcement remain future work. No prices or PSP assumptions.

Errors: 401 unauthenticated, 403 permission, 404 missing entity, 409 conflicting
operation, 422 invalid parameters, 503 storage unavailable. All responses use the
existing safe error envelope. No access to another user's subscription from public
routes.
