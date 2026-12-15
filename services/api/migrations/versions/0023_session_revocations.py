"""Durable per-credential-version provider session revocation outbox."""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE security.provider_session_revocations (
            provider_id uuid NOT NULL,
            account_id uuid NOT NULL,
            credential_version integer NOT NULL CHECK (credential_version > 0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            processed_at timestamptz,
            next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            lease_token uuid,
            lease_until timestamptz,
            PRIMARY KEY (provider_id, account_id, credential_version),
            CHECK ((lease_token IS NULL) = (lease_until IS NULL)),
            FOREIGN KEY (account_id, provider_id)
                REFERENCES providers.provider_accounts(id, provider_id)
        )
    """)
    op.execute("""
        CREATE INDEX provider_session_revocations_due_idx
        ON security.provider_session_revocations(next_attempt_at, created_at)
        WHERE processed_at IS NULL
    """)
    op.execute("GRANT SELECT, INSERT, UPDATE ON security.provider_session_revocations TO ai_core")


def downgrade() -> None:
    op.execute("DROP TABLE security.provider_session_revocations")
