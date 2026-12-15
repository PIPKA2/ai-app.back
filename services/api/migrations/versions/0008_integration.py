"""Integration (immutable DDL snapshot)."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA integration")
    op.execute("GRANT USAGE ON SCHEMA integration TO ai_core")
    op.execute("""
CREATE TABLE integration.outbox (
    id uuid PRIMARY KEY,
    event_type text NOT NULL,
    aggregate_id uuid NOT NULL,
    exchange_name text NOT NULL,
    routing_key text NOT NULL,
    payload jsonb NOT NULL,
    available_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    publish_attempts integer NOT NULL DEFAULT 0 CHECK (publish_attempts >= 0),
    lease_until timestamptz,
    lease_token uuid,
    CHECK ((lease_until IS NULL) = (lease_token IS NULL))
)
""")
    op.execute("""
CREATE INDEX outbox_pending_idx ON integration.outbox (available_at, created_at)
    WHERE published_at IS NULL
""")
    op.execute("""
CREATE TABLE integration.inbox (
    consumer_name text NOT NULL,
    message_id uuid NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer_name, message_id)
)
""")
    op.execute("""
CREATE TABLE security.audit_log (
    id uuid PRIMARY KEY,
    actor_type text NOT NULL,
    actor_id text NOT NULL,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
)
""")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE integration.outbox TO ai_core")
    op.execute("GRANT SELECT, INSERT ON TABLE integration.inbox TO ai_core")
    op.execute("GRANT SELECT, INSERT ON TABLE security.audit_log TO ai_core")


def downgrade() -> None:
    # Destructive: disposable DB or approved rollback only.
    op.execute("DROP TABLE security.audit_log")
    op.execute("DROP TABLE integration.inbox")
    op.execute("DROP TABLE integration.outbox")
    op.execute("DROP SCHEMA integration")
