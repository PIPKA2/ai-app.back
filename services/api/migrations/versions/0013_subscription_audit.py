"""Audit manual subscription lifecycle operations."""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
ALTER TABLE subscriptions.events
    ADD COLUMN event_type text NOT NULL DEFAULT 'legacy',
    ADD COLUMN actor_id uuid REFERENCES identity.user_accounts(id),
    ADD COLUMN reason text,
    ADD CONSTRAINT ck_subscription_event_audit CHECK (
        (event_type IN ('legacy','expired') AND actor_id IS NULL AND reason IS NULL)
        OR (event_type IN ('manual_grant','manual_revoke') AND actor_id IS NOT NULL
            AND reason IS NOT NULL AND char_length(btrim(reason)) BETWEEN 1 AND 500)
    )
""")


def downgrade() -> None:
    op.execute("""
ALTER TABLE subscriptions.events DROP CONSTRAINT ck_subscription_event_audit,
    DROP COLUMN reason, DROP COLUMN actor_id, DROP COLUMN event_type
""")
