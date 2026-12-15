"""Read-only historical analytics replay projection and bounded seek index."""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE INDEX outbox_analytics_replay_idx ON integration.outbox (created_at, id)
        WHERE exchange_name = 'generation.events.v1' AND published_at IS NOT NULL
    """)
    op.execute("""
        CREATE VIEW integration.published_analytics_events WITH (security_barrier=true) AS
        SELECT id, aggregate_id, event_type, exchange_name, routing_key, payload, created_at
        FROM integration.outbox
        WHERE exchange_name = 'generation.events.v1' AND published_at IS NOT NULL
    """)
    op.execute("REVOKE ALL ON integration.published_analytics_events FROM PUBLIC")
    # A deployment operator grants SELECT only to its dedicated replay login.


def downgrade() -> None:
    op.execute("DROP VIEW integration.published_analytics_events")
    op.execute("DROP INDEX integration.outbox_analytics_replay_idx")
