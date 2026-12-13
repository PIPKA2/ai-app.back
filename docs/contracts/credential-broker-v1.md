# Credential broker authorization (internal service, not yet an HTTP route)

`CredentialBroker.issue(identity, claim)` is the internal API-key-only grant path.
An authenticated `ServiceIdentity` and a persisted claim are required. Migration
0017 adds `worker_service_id` and `worker_auth_version` to attempts, with a
same-provider foreign key. An old, unbound attempt cannot receive credentials.
The Stage 10 claim writer must atomically set service ID, auth version, instance ID,
lease expiry and fence. There is deliberately no API to self-assign a claim.

The SQL authorization joins the persisted attempt, account, pinned credential,
service identity, route, manifest, generation and held reservation. No caller
account or credential ID is accepted. It verifies service ownership, current
service version, worker instance, fence, claim expiry, phase, and credential policy.

* Submit: durable `submitting` intent, no external task ID, unexpired generation,
  enabled provider/model/route/access, active account and credential, ready
  non-draining worker.
* Poll: known external task ID, processing/unknown attempt, processing/cancel
  requested/needs reconciliation generation; active or draining account; active or
  retiring credential. A live draining worker may finish already claimed work.
* Cancel: same poll constraints plus a durable cancel-requested generation.

The registry record must match instance, service, auth version and route manifest.
The SQL repository records the claim check before KMS access. The broker decrypts
outside the SQL transaction; then rechecks the SQL binding, writes audit metadata
and rechecks the Redis lease before returning only the API key, account ID and
credential version in process memory. A missing KMS/key, revoked credential,
expired lease or unavailable dependency fails closed. The SQL and Redis checks
are not a distributed atomic transaction: claim revalidation immediately before
upstream I/O is mandatory. A worker that has already received a key is trusted
with it; revoking a local claim does not revoke an external API key.

Password and OAuth accounts require separately authorized account-auth claims and
an encrypted Redis Auth token flow. This generation path will not return those
passwords or client secrets. For now the query conservatively uses the current
approved route's manifest; Stage 09 must pin immutable routing snapshots for
existing attempts before changing catalog routes under load.

No broker HTTP endpoint, credential provisioning for RabbitMQ, worker claim
writer, account-health activation or production KMS is included in this stage.
No real external platform requests are made. Unit tests cover policy and envelope
integrity with mocked repositories, and SQL compilation/offline migration checks;
actual PostgreSQL permission/locking and Redis acceptance are still required.
