# M2 — reliable mock generation acceptance

Status: MVP gate A passed on the runtime baseline; extended admission and reservation integration checks passed. Broader unverified scenarios remain separately tracked below.

## Evidence

Runtime baseline: commit `eaf439fe35b5cc822a319b402e26437b3c83aea3`.

- [CI](https://github.com/PIPKA2/ai-app.back/actions/runs/49656968949): success; Ruff zero violations, MyPy 329 files, 488 tests passed and 14 opt-in integration tests skipped.
- [Integration contracts](https://github.com/PIPKA2/ai-app.back/actions/runs/49656968954): success; 14 tests passed on actual PostgreSQL, Redis and RabbitMQ; scoped Control Runtime startup and graceful shutdown verified.
- [Disposable mock acceptance](https://github.com/PIPKA2/ai-app.back/actions/runs/49656968875): success; `PASS: isolated stack acceptance and cleanup`. Verified paid PNG/MP4 jobs, duplicate submission, worker crash after confirmed upstream acceptance, private HTTPS downloads, cross-tenant denial, exact ledger effects and upstream job count.

## Scope and release gate

The implementation guide defines M2 as stages 08–12. The basic MVP gate A requires a successful live mock pipeline, not just component tests. The broader acceptance scenarios include 100 duplicate requests, 100 jobs across five dispatcher replicas, broker restart, crashes before submission and during polling, ambiguous remote acceptance, cancellation races and provider cooldown behavior. The above CI totals alone do not prove all these scenarios; keep unverified scenarios open. The extended suite now exercises 100 duplicate admissions and capacity contention across five repository instances (not five deployed replicas). The latter test checks both the concurrent upper bound and eventual filling after SKIP LOCKED deferrals. [Extended integration run](https://github.com/PIPKA2/ai-app.back/actions/runs/49658349020) passed all 15 tests, including 100 concurrent duplicate admissions and 100 reservations across five repository instances, with at most three concurrent held slots and eventual filling after lock deferrals.

Use `make mock-acceptance` with the disposable environment and trusted pinned storage images as described in [mock pipeline](mock-pipeline.md). Never run failure injection against a normal or production stack. Preserve sanitized run links. Do not mark the broader acceptance scenarios as passed without their own evidence.
