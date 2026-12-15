"""Audit metadata for immutable administrator adjustments."""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
ALTER TABLE billing.wallet_ledger
    ADD COLUMN actor_id uuid REFERENCES identity.user_accounts(id),
    ADD COLUMN reason text,
    ADD CONSTRAINT ck_ledger_adjustment_metadata CHECK (
        (actor_id IS NULL AND reason IS NULL AND entry_type <> 'adjustment') OR
        (actor_id IS NOT NULL AND reason IS NOT NULL AND entry_type = 'adjustment'
         AND char_length(btrim(reason)) BETWEEN 1 AND 500
         AND delta_available <> 0 AND delta_reserved = 0)
    ) NOT VALID
""")
    op.execute(
        "ALTER TABLE billing.wallet_ledger VALIDATE CONSTRAINT ck_ledger_adjustment_metadata"
    )


def downgrade() -> None:
    op.execute("""
ALTER TABLE billing.wallet_ledger DROP CONSTRAINT ck_ledger_adjustment_metadata,
    DROP COLUMN reason, DROP COLUMN actor_id
""")
