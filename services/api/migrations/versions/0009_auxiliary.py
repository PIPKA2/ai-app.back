"""Operational accounting and audit facts (immutable DDL snapshot)."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE billing.refunds (
    id uuid PRIMARY KEY,
    original_ledger_id uuid NOT NULL REFERENCES billing.wallet_ledger(id),
    amount bigint NOT NULL CHECK (amount > 0),
    reason text NOT NULL,
    operation_key text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
)
""")
    op.execute("""
CREATE TABLE billing.provider_cost_events (
    id uuid PRIMARY KEY,
    attempt_id uuid NOT NULL REFERENCES generation.generation_attempts(id),
    amount numeric(24,8) NOT NULL,
    unit text NOT NULL,
    cost_kind text NOT NULL CHECK (cost_kind IN ('estimate','charge','adjustment')),
    source text NOT NULL,
    operation_key text NOT NULL UNIQUE,
    valuation_snapshot jsonb,
    occurred_at timestamptz NOT NULL,
    CHECK (amount >= 0 OR cost_kind = 'adjustment')
)
""")
    op.execute("""
CREATE TABLE billing.payment_webhook_inbox (
    payment_provider text NOT NULL,
    event_id text NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (payment_provider, event_id)
)
""")
    op.execute(
        "CREATE INDEX provider_cost_attempt_idx ON billing.provider_cost_events (attempt_id, "
        "occurred_at)"
    )
    op.execute(
        "CREATE INDEX security_audit_resource_idx ON security.audit_log (resource_type, "
        "resource_id, created_at)"
    )
    op.execute("GRANT SELECT, INSERT ON TABLE billing.refunds TO ai_core")
    op.execute("GRANT SELECT, INSERT ON TABLE billing.provider_cost_events TO ai_core")
    op.execute("GRANT SELECT, INSERT ON TABLE billing.payment_webhook_inbox TO ai_core")


def downgrade() -> None:
    op.execute("DROP INDEX security.security_audit_resource_idx")
    op.execute("DROP TABLE billing.payment_webhook_inbox")
    op.execute("DROP TABLE billing.provider_cost_events")
    op.execute("DROP TABLE billing.refunds")
