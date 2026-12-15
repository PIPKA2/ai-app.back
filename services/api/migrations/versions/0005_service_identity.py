"""Service identity (immutable DDL snapshot)."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE security.service_identities (
    id uuid PRIMARY KEY,
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    name text NOT NULL,
    bootstrap_secret_hash text,
    workload_subject text UNIQUE,
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(provider_id, name),
    CHECK (bootstrap_secret_hash IS NOT NULL OR workload_subject IS NOT NULL)
)
""")
    op.execute("""
CREATE TABLE security.service_broker_credentials (
    id uuid PRIMARY KEY,
    service_id uuid NOT NULL REFERENCES security.service_identities(id),
    version integer NOT NULL CHECK (version > 0),
    ciphertext bytea NOT NULL,
    nonce bytea NOT NULL CHECK (octet_length(nonce) = 12),
    wrapped_dek bytea NOT NULL,
    kek_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('active','retiring','revoked')),
    UNIQUE(service_id, version)
)
""")
    op.execute("""
CREATE UNIQUE INDEX one_active_broker_credential
    ON security.service_broker_credentials(service_id) WHERE status = 'active'
""")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE security.service_identities TO ai_core")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON TABLE security.service_broker_credentials TO ai_core"
    )


def downgrade() -> None:
    # Destructive: disposable DB or approved rollback only.
    op.execute("DROP TABLE security.service_broker_credentials")
    op.execute("DROP TABLE security.service_identities")
