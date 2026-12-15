"""Create identity schema (immutable DDL snapshot)."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA identity")
    op.execute("GRANT USAGE ON SCHEMA identity TO ai_core")
    op.execute("""
CREATE TABLE identity.user_accounts (
    id UUID NOT NULL,
    email TEXT NOT NULL,
    password_hash TEXT,
    status TEXT DEFAULT 'active' NOT NULL,
    role TEXT DEFAULT 'user' NOT NULL,
    display_name TEXT,
    email_verified_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_user_accounts PRIMARY KEY (id),
    CONSTRAINT ck_user_accounts_status CHECK (status IN ('active','suspended','deleted')),
    CONSTRAINT ck_user_accounts_role CHECK (role IN ('user','support','admin'))
)
""")
    op.execute("CREATE UNIQUE INDEX user_email_unique ON identity.user_accounts (lower(email))")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE identity.user_accounts TO ai_core")
    op.execute("""
CREATE TABLE identity.user_api_keys (
    id UUID NOT NULL,
    user_id UUID NOT NULL,
    prefix TEXT NOT NULL,
    key_hash BYTEA NOT NULL,
    scopes TEXT[] NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE,
    revoked_at TIMESTAMP WITH TIME ZONE,
    last_used_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT pk_user_api_keys PRIMARY KEY (id),
    CONSTRAINT fk_user_api_keys_user_id_user_accounts FOREIGN KEY(user_id) REFERENCES
        identity.user_accounts (id),
    CONSTRAINT uq_user_api_keys_key_hash UNIQUE (key_hash)
)
""")
    op.execute("CREATE INDEX ix_user_api_keys_user_id ON identity.user_api_keys (user_id)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE identity.user_api_keys TO ai_core")
    op.execute("""
CREATE TABLE identity.user_limits (
    user_id UUID NOT NULL,
    max_active_generations INTEGER NOT NULL,
    max_pending_generations INTEGER NOT NULL,
    daily_credit_limit BIGINT NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_user_limits PRIMARY KEY (user_id),
    CONSTRAINT ck_user_limits_active_nonnegative CHECK (max_active_generations >= 0),
    CONSTRAINT ck_user_limits_pending_nonnegative CHECK (max_pending_generations >= 0),
    CONSTRAINT ck_user_limits_daily_nonnegative CHECK (daily_credit_limit >= 0),
    CONSTRAINT fk_user_limits_user_id_user_accounts FOREIGN KEY(user_id) REFERENCES
        identity.user_accounts (id)
)
""")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE identity.user_limits TO ai_core")
    op.execute("""
CREATE TABLE identity.user_auth_events (
    id UUID NOT NULL,
    user_id UUID NOT NULL,
    event_type TEXT NOT NULL,
    session_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_user_auth_events PRIMARY KEY (id),
    CONSTRAINT fk_user_auth_events_user_id_user_accounts FOREIGN KEY(user_id) REFERENCES
        identity.user_accounts (id)
)
""")
    op.execute("CREATE INDEX ix_user_auth_events_user_id ON identity.user_auth_events (user_id)")
    op.execute("GRANT SELECT, INSERT ON TABLE identity.user_auth_events TO ai_core")


def downgrade() -> None:
    # Destructive: run only on a disposable DB or explicitly approved rollback.
    op.drop_table("user_auth_events", schema="identity")
    op.drop_table("user_limits", schema="identity")
    op.drop_table("user_api_keys", schema="identity")
    op.drop_table("user_accounts", schema="identity")
    op.execute("DROP SCHEMA identity")
