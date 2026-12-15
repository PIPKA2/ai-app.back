"""Create billing schema (immutable DDL snapshot)."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA billing")
    op.execute("GRANT USAGE ON SCHEMA billing TO ai_core")
    op.execute("""
CREATE TABLE billing.user_wallets (
    id UUID NOT NULL,
    user_id UUID NOT NULL,
    unit TEXT DEFAULT 'CREDIT' NOT NULL,
    available_balance BIGINT DEFAULT 0 NOT NULL,
    reserved_balance BIGINT DEFAULT 0 NOT NULL,
    version BIGINT DEFAULT 0 NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_user_wallets PRIMARY KEY (id),
    CONSTRAINT uq_user_wallets_user_id UNIQUE (user_id, unit),
    CONSTRAINT ck_user_wallets_available_nonnegative CHECK (available_balance >= 0),
    CONSTRAINT ck_user_wallets_reserved_nonnegative CHECK (reserved_balance >= 0),
    CONSTRAINT ck_user_wallets_version_nonnegative CHECK (version >= 0),
    CONSTRAINT fk_user_wallets_user_id_user_accounts FOREIGN KEY(user_id) REFERENCES
        identity.user_accounts (id)
)
""")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE billing.user_wallets TO ai_core")


def downgrade() -> None:
    # Destructive: run only on a disposable DB or explicitly approved rollback.
    op.drop_table("user_wallets", schema="billing")
    op.execute("DROP SCHEMA billing")
