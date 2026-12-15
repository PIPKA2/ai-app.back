# M3 release gate — analytics and administrative operations

Status: **open**. The implementation guide v1.0 defines M3 as stages 13–14.
Do not begin the planned refactoring or M4 as an implicit substitute for
remaining M3 work.

## Stage 13 evidence

- [Baseline CI](https://github.com/PIPKA2/ai-app.back/actions/runs/49671171022):
  passed, including locked dependencies, Ruff, MyPy and tests.
- [Analytics integration](https://github.com/PIPKA2/ai-app.back/actions/runs/49670847465):
  passed, including dedup before merges, bounded reconciliation, scoped reads,
  short outage, and metrics.
- [M2 integration after migration 0026](https://github.com/PIPKA2/ai-app.back/actions/runs/49670728067):
  passed.
- [Sustained outage](https://github.com/PIPKA2/ai-app.back/actions/runs/49670847476):
  passed (600 seconds, held delivery, backlog drain and unique facts).
- [Paid core outage/recovery](https://github.com/PIPKA2/ai-app.back/actions/runs/49671171030):
  passed, including paid generation and report recovery without gateway restart.
- [Freshness and as_of](https://github.com/PIPKA2/ai-app.back/actions/runs/49671550942):
  passed.
- Terminal event v2 and migration 0007 add sanitized dimension, credit,
  normalized terminal error and duration fields. Old facts retain NULL fields.
  [Producer and relay CI](https://github.com/PIPKA2/ai-app.back/actions/runs/49674274730)
  and [PostgreSQL integration](https://github.com/PIPKA2/ai-app.back/actions/runs/49674274680)
  passed on 3aab22e.
- The new bounded terminal-performance report and expanded v2 reconciliation
  are implemented at b85f3a2; [live analytics verification](https://github.com/PIPKA2/ai-app.back/actions/runs/49674489356)
  and [CI](https://github.com/PIPKA2/ai-app.back/actions/runs/49674489410)
  are not yet confirmed at this record. See analytics.md for deployment order.

Remaining: provider error breakdown, capacity/slot utilization history,
pseudonymous cohort aggregates and retention policy. Actual vendor charges and
monetary margin require authorized vendor and accounting/payment evidence;
do not fabricate financial facts. Terminal attempt duration covers the final
attempt, not every attempted dispatch.

## Stage 14

Single-account management, model access, catalog approval, dispatch limits,
price updates, service identities and audited credit adjustments remain in
scope. Support may read redacted generations only; financial and credential
access require admin.

- [Support reads](https://github.com/PIPKA2/ai-app.back/actions/runs/49672333355):
  PostgreSQL integration passed.
- [100-account import and disable](https://github.com/PIPKA2/ai-app.back/actions/runs/49672401279):
  passed, including dry-run, duplicates, ciphertext and audit rows.
- [Provider/worker listing](https://github.com/PIPKA2/ai-app.back/actions/runs/49672545900):
  CI passed.
- [Credential metadata and local revoke](https://github.com/PIPKA2/ai-app.back/actions/runs/49672795255):
  integration passed. Revoke requires disabled, unused account; no claim of
  upstream revocation.
- [Safe drain and disable](https://github.com/PIPKA2/ai-app.back/actions/runs/49673050110):
  integration passed, rejects held reservations and preserves polling for
  draining accounts.
- [Audited fenced reconciliation](https://github.com/PIPKA2/ai-app.back/actions/runs/49673362387):
  integration passed for a known upstream task and evidence-attested resume.
  Unknown external task ID is deliberately not retried.
- [Worker supervisor stop race](https://github.com/PIPKA2/ai-app.back/actions/runs/49673435970):
  CI passed after the fix.
- Queue/DLQ read-only observations implemented; baseline CI passed on 3aab22e,
  expanded live scoped-monitor contract pending in the b85f3a2 workflow.

Remaining: authorized account session onboarding/relink and refresh/check
workflow, manual reconciliation when upstream submission is ambiguous and
there is no known external task ID, and the outstanding live verification.
No blind retry or manual balance mutation is permitted.

PSP/currency/tax/refund decisions remain unspecified. Keep real payments
disabled; audited test/admin adjustments are not payments. Stage 14 acceptance
requires duplicate signed webhook credit tests only if real payments enabled.
The separate M2 extended scenarios remain tracked in m2-acceptance.md.
