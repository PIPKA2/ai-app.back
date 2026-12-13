# Control API: submit credential and receipt (v1)

Scope: an already durably claimed `attempt.submit` command, API-key accounts only.
Both endpoints are Control-only; service bearer authentication, private TLS transport
and body/credential log exclusion are required. No Gateway route, user API key,
raw password, OAuth secret or access/refresh token delivery is supported here.

## POST /internal/v1/attempts/submit-credentials

Request: `attempt_id`, `instance_id` (UUID), `fence` (positive strict integer).
The server derives the pinned credential and account from the attempt. Requires
an existing `submitting` intent, live matching worker and manifest, current service
identity/version, held provider and user reserves, healthy active account and active
credential. The broker rechecks after decrypting and audits authorization. The response
contains `account_id`, `credential_version` and the API key; `Cache-Control: no-store`.
No grant without an injected credential key provider. This is not an independent
submission permit. SecretStr is unmasked solely in this explicit response. Disable
HTTP body logging and require TLS on the internal network.

Errors: 401 invalid service token, 403 claim denied, 409 account authentication
required, 422 invalid request, 503 unavailable broker. Never expose raw KMS errors.

## POST /internal/v1/attempts/submit-receipt

Request: `generation_id`, `attempt_id`, `instance_id`, `fence`, `external_task_id`
(nonempty string, max 256). Requires the matching live service/version/instance,
manifest and unexpired attempt lease. Draining workers can report earlier work.

- `200 {"recorded":true}`: transaction committed task ID, submitting -> processing,
  submitted_at, first next_poll_at, generation state version, event and outbox.
- `200 {"recorded":false}`: same task ID already recorded in processing with the
  same valid binding. No extra event, no version increment, no reserve change.
- `409 SUBMIT_RECEIPT_DENIED`: expired, mismatched or conflicting binding/ID/state.
- `503 ATTEMPT_UNAVAILABLE`: storage or registry unavailable.

The provider/account/task ID uniqueness constraint remains authoritative. Receipt
writes lock generation before attempt, in the same order as quarantine. Both holds
remain untouched. Task IDs and keys are excluded from event payloads. Terminal
provider responses with an ID still enter processing; terminal verification and media
settlement are a later step. A late response after quarantine is not accepted by this
endpoint; it requires a separate reconciliation flow.

## SDK SubmitExecutor

Given the original claimed command: request one-shot intent, get the minimal
credential, check account and runtime readiness, call adapter.submit at most once,
then immediately record task ID. The upstream call has a 10s timeout and a local
25s execution budget (server submit lease is 30s). Retry only a transiently
unconfirmed receipt, once, with the exact same binding and task ID. Never retry the
external submission on ambiguous errors. Failed receipt, lost intent or uncertain
submit leave reservations intact for recovery. Caller must not supply arbitrary
commands or launch the executor as an automatic consumer yet. The existing
reserved-claim recovery, polling claim scheduler, account health activation,
KMS production integration and reconciliation must be completed first.

## Verification

`tests/test_submit_receipts.py` covers transaction order, replay, rollback, lease,
executor failure boundaries and real ASGI HTTP requests to test Control and Mock
Provider with substituted auth/resources. The parametrized PostgreSQL test in
`tests/test_dispatcher_postgresql_integration.py` checks concurrent receipts on a
migrated disposable database (`TEST_BILLING_DATABASE_URL`). Run against a fresh DB
only. These checks are not proof of live RabbitMQ or provider operation.
