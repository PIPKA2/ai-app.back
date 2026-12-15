# M3 release gate — analytics and administrative operations

Status: open. The implementation guide v1.0 defines M3 as stages 13–14, not
only ClickHouse ingestion. Do not begin the planned refactoring or M4 as an
implicit substitute for missing M3 work.

## Stage 13 evidence

- [Baseline CI](https://github.com/PIPKA2/ai-app.back/actions/runs/49671171022):
  passed, including locked dependencies, Ruff, MyPy and tests.
- [Analytics integration](https://github.com/PIPKA2/ai-app.back/actions/runs/49670847465):
  passed, including dedup before merges, bounded reconciliation, scoped reads,
  short outage, and metrics.
- [M2 integration after migration 0026](https://github.com/PIPKA2/ai-app.back/actions/runs/49670728067):
  passed.
- [Sustained outage](https://github.com/PIPKA2/ai-app.back/actions/runs/49670847476):
  pending at this record; record the actual result.
- [Paid core outage/recovery](https://github.com/PIPKA2/ai-app.back/actions/runs/49671171030):
  pending at this record; record the actual result.
- Admin freshness/as_of added, verification pending.
- Remaining report scope from guide §15: model/provider terminal volume,
  latency and success rate, attempt terminal/error and duration facts,
  capacity-history utilization, pseudonymous cohort, retention policy.
  Actual vendor charges and monetary margin need authorized vendor and
  accounting/payment evidence; do not fabricate financial facts.

## Stage 14

Existing single-account management, model access, catalog approval, dispatch
limits, price updates, service identities and audited credit adjustments
remain in scope. Admin support reads are implemented for users, wallets/ledger
and generations. Support role is limited to the redacted generation view;
no financial or credential access.

Remaining: verify admin support live SQL and HTTP, provider/worker listings,
bulk account import with dry-run and audited per-row results, session and
credential revocation/check workflows, verified manual attempt reconciliation,
queue/DLQ visibility, 100-account administrative acceptance and safe draining.
Do not blindly retry uncertain upstream submissions or manually change balances.

PSP/currency/tax/refund decisions remain unspecified. Keep real payments
disabled; audited test/admin adjustments are not payments. Stage 14 acceptance
requires duplicate signed webhook credit tests only if real payments enabled.

The separate M2 extended scenarios remain tracked in m2-acceptance.md.
