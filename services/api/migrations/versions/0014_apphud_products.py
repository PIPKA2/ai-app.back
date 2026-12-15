"""Explicit Apphud product to local versioned plan mapping."""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE subscriptions.apphud_products (
    app_uid text NOT NULL CHECK (char_length(app_uid) BETWEEN 1 AND 256),
    environment text NOT NULL CHECK (environment IN ('sandbox','production')),
    store text NOT NULL CHECK (char_length(store) BETWEEN 1 AND 64),
    product_id text NOT NULL CHECK (char_length(product_id) BETWEEN 1 AND 256),
    plan_id uuid NOT NULL REFERENCES subscriptions.plans(id),
    PRIMARY KEY (app_uid, environment, store, product_id)
)
""")
    op.execute("GRANT SELECT ON subscriptions.apphud_products TO ai_core")


def downgrade() -> None:
    op.execute("DROP TABLE subscriptions.apphud_products")
