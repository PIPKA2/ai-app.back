"""Read-only aggregate of unpublished analytics events, without payload access."""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE VIEW integration.analytics_outbox_backlog WITH (security_barrier=true) AS
        SELECT count(*) AS pending,
               count(*) FILTER (WHERE available_at <= statement_timestamp()
                   AND (lease_until IS NULL OR lease_until <= statement_timestamp())) AS ready,
               count(*) FILTER (WHERE lease_until > statement_timestamp()) AS leased,
               min(created_at) AS oldest_at
        FROM integration.outbox
        WHERE exchange_name = 'generation.events.v1' AND published_at IS NULL
    """)
    op.execute("REVOKE ALL ON integration.analytics_outbox_backlog FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP VIEW integration.analytics_outbox_backlog")
