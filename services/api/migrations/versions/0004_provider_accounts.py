"""Provider accounts (immutable DDL snapshot)."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA security")
    op.execute("GRANT USAGE ON SCHEMA security TO ai_core")
    op.execute("""
CREATE TABLE providers.provider_accounts (
    id uuid PRIMARY KEY,
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    label text NOT NULL,
    external_account_id text,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','active','disabled','invalid','draining')),
    priority integer NOT NULL DEFAULT 100,
    max_concurrent_tasks integer NOT NULL DEFAULT 1 CHECK (max_concurrent_tasks > 0),
    active_tasks integer NOT NULL DEFAULT 0 CHECK (active_tasks >= 0),
    balance numeric(24,8) CHECK (balance >= 0),
    reserved_balance numeric(24,8) NOT NULL DEFAULT 0 CHECK (reserved_balance >= 0),
    balance_unit text,
    balance_checked_at timestamptz,
    cooldown_until timestamptz,
    health_status text NOT NULL DEFAULT 'unknown',
    last_health_at timestamptz,
    last_assigned_at timestamptz,
    rate_limits jsonb NOT NULL DEFAULT '{}',
    metadata jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, label),
    UNIQUE (id, provider_id)
)
""")
    op.execute("""
CREATE INDEX provider_account_routing_idx
    ON providers.provider_accounts (provider_id, status, cooldown_until, priority)
""")
    op.execute("""
CREATE UNIQUE INDEX provider_external_account_unique
    ON providers.provider_accounts (provider_id, external_account_id)
    WHERE external_account_id IS NOT NULL
""")
    op.execute("""
CREATE TABLE security.provider_credentials (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES providers.provider_accounts(id),
    purpose text NOT NULL DEFAULT 'generation',
    auth_type text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    ciphertext bytea NOT NULL,
    nonce bytea NOT NULL CHECK (octet_length(nonce) = 12),
    wrapped_dek bytea NOT NULL,
    kek_id text NOT NULL,
    encryption_alg text NOT NULL DEFAULT 'AES-256-GCM',
    status text NOT NULL CHECK (status IN ('active','retiring','revoked')),
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_validated_at timestamptz,
    UNIQUE (account_id, purpose, version),
    UNIQUE (id, account_id)
)
""")
    op.execute("""
CREATE UNIQUE INDEX one_active_credential_per_purpose
    ON security.provider_credentials (account_id, purpose) WHERE status = 'active'
""")
    op.execute("""
CREATE TABLE providers.account_model_access (
    account_id uuid NOT NULL,
    provider_model_id uuid NOT NULL,
    provider_id uuid NOT NULL,
    FOREIGN KEY (account_id, provider_id) REFERENCES providers.provider_accounts(id, provider_id),
    FOREIGN KEY (provider_model_id, provider_id) REFERENCES catalog.provider_models(id,
        provider_id),
    enabled boolean NOT NULL DEFAULT true,
    PRIMARY KEY (account_id, provider_model_id)
)
""")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE providers.provider_accounts TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE security.provider_credentials TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE providers.account_model_access TO ai_core")


def downgrade() -> None:
    # Destructive: disposable DB or approved rollback only.
    op.execute("DROP TABLE providers.account_model_access")
    op.execute("DROP TABLE security.provider_credentials")
    op.execute("DROP TABLE providers.provider_accounts")
    op.execute("DROP SCHEMA security")
