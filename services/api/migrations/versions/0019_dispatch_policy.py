"""Explicit provider capacity and fixed upstream cost approval; default deny."""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE providers.dispatch_limits (
    provider_id uuid PRIMARY KEY REFERENCES providers.providers(id),
    max_active_tasks integer NOT NULL CHECK (max_active_tasks BETWEEN 1 AND 10000)
)
""")
    op.execute("""
CREATE TABLE catalog.route_dispatch_costs (
    route_id uuid PRIMARY KEY REFERENCES catalog.provider_models(id),
    estimated_cost numeric(24,8) NOT NULL CHECK (estimated_cost >= 0 AND estimated_cost <>
        'NaN'::numeric),
    cost_unit text NOT NULL CHECK (length(cost_unit) BETWEEN 1 AND 32)
)
""")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON providers.dispatch_limits, "
        "catalog.route_dispatch_costs TO ai_core"
    )


def downgrade() -> None:
    op.execute("DROP TABLE catalog.route_dispatch_costs")
    op.execute("DROP TABLE providers.dispatch_limits")
