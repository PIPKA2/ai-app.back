"""Bounded read-only projection of historical ledger rows without outbox events."""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE INDEX wallet_ledger_analytics_replay_idx
        ON billing.wallet_ledger (created_at, id)
    """)
    op.execute("""
        CREATE VIEW integration.legacy_ledger_analytics_events
        WITH (security_barrier=true) AS
        SELECT l.id, l.wallet_id AS aggregate_id,
            'billing.ledger.recorded'::text AS event_type,
            'generation.events.v1'::text AS exchange_name,
            'billing.ledger.recorded'::text AS routing_key,
            jsonb_strip_nulls(jsonb_build_object(
                'event_id', l.id, 'schema_version', 1, 'wallet_id', l.wallet_id,
                'user_ref', l.user_id, 'generation_id', l.generation_id,
                'entry_type', l.entry_type, 'unit', w.unit,
                'delta_available', l.delta_available, 'delta_reserved', l.delta_reserved,
                'available_after', l.available_after, 'reserved_after', l.reserved_after
            )) AS payload,
            l.created_at
        FROM billing.wallet_ledger l
        JOIN billing.user_wallets w ON w.id = l.wallet_id AND w.user_id = l.user_id
        WHERE NOT EXISTS (SELECT 1 FROM integration.outbox o WHERE o.id = l.id)
    """)
    op.execute("REVOKE ALL ON integration.legacy_ledger_analytics_events FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP VIEW integration.legacy_ledger_analytics_events")
    op.execute("DROP INDEX billing.wallet_ledger_analytics_replay_idx")
