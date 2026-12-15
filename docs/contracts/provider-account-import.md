# Bulk provider account import v1

POST /admin/v1/providers/{provider}/accounts/import accepts an authenticated
active admin session and JSON {"dry_run":true,"items":[CreateAccountRequest]}.
1..100 rows, default dry_run=true. Malformed request is 422 without echoing
credential input. Duplicate exact labels within the request are rejected for
all occurrences; existing labels are conflicts. Label comparison follows the
database's exact (provider_id,label) uniqueness constraint.

HTTP 200 returns dry_run and one result per input row, identified by zero-based
index. Status is valid, created, invalid, conflict or unavailable, and account_id
is present only for created. No labels or secrets are echoed. Dry run checks
provider existence, duplicate labels, credential shape and ability to encrypt
but writes nothing. It cannot guarantee a future create succeeds. The real
import commits each valid row in its own existing audited create transaction;
a retry cannot create a second account for the same label, and reports conflict
rather than silently rotating credentials. This is partial success, not a
single atomic import nor a cached idempotency response. Stop and retry
unavailable rows after investigating. No plaintext credential files.
