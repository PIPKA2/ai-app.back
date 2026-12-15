"""Subscription state and durable output metadata."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA subscriptions")
    op.execute("GRANT USAGE ON SCHEMA subscriptions TO ai_core")
    op.execute("""
CREATE TABLE subscriptions.plans (
    id uuid PRIMARY KEY,
    slug text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    enabled boolean NOT NULL DEFAULT false,
    entitlements jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (slug, version)
)
""")
    op.execute("""
CREATE TABLE subscriptions.user_subscriptions (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    plan_id uuid NOT NULL REFERENCES subscriptions.plans(id),
    status text NOT NULL CHECK (status IN
        ('pending','trialing','active','past_due','cancelled','expired')),
    period_start timestamptz NOT NULL,
    period_end timestamptz NOT NULL,
    cancel_at_period_end boolean NOT NULL DEFAULT false,
    payment_provider text,
    external_subscription_id text,
    version bigint NOT NULL DEFAULT 0 CHECK (version >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (period_end > period_start),
    CHECK ((payment_provider IS NULL) = (external_subscription_id IS NULL)),
    UNIQUE (payment_provider, external_subscription_id)
)
""")
    op.execute("""
CREATE UNIQUE INDEX one_current_subscription_per_user
ON subscriptions.user_subscriptions(user_id)
WHERE status IN ('trialing','active','past_due')
""")
    op.execute("""
CREATE TABLE subscriptions.events (
    id uuid PRIMARY KEY,
    subscription_id uuid NOT NULL REFERENCES subscriptions.user_subscriptions(id),
    operation_key text NOT NULL UNIQUE,
    status text NOT NULL CHECK (status IN
        ('pending','trialing','active','past_due','cancelled','expired')),
    version bigint NOT NULL CHECK (version >= 0),
    occurred_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (subscription_id, version)
)
""")
    op.execute("GRANT SELECT, INSERT ON subscriptions.plans TO ai_core")
    op.execute("GRANT UPDATE (enabled) ON subscriptions.plans TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON subscriptions.user_subscriptions TO ai_core")
    op.execute("GRANT SELECT, INSERT ON subscriptions.events TO ai_core")
    op.execute("""
ALTER TABLE generation.assets
    ADD COLUMN attempt_id uuid,
    ADD COLUMN output_index integer CHECK (output_index >= 0),
    ADD COLUMN storage_state text NOT NULL DEFAULT 'ready'
        CHECK (storage_state IN ('pending','ready','quarantined','deleted')),
    ADD CONSTRAINT fk_asset_attempt_generation FOREIGN KEY (attempt_id, generation_id)
        REFERENCES generation.generation_attempts(id, generation_id),
    ADD CONSTRAINT ck_asset_output_pair CHECK (
        (attempt_id IS NULL AND output_index IS NULL) OR
        (attempt_id IS NOT NULL AND generation_id IS NOT NULL AND output_index IS NOT NULL
         AND kind IN ('image','video','thumbnail'))),
    ADD CONSTRAINT uq_asset_attempt_output UNIQUE (attempt_id, output_index)
""")
    op.execute(
        "CREATE INDEX assets_owner_history_idx ON generation.assets(user_id, created_at DESC, "
        "id DESC)"
    )
    op.execute(
        "CREATE INDEX subscriptions_user_history_idx ON "
        "subscriptions.user_subscriptions(user_id, created_at DESC, id DESC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX subscriptions.subscriptions_user_history_idx")
    op.execute("DROP INDEX generation.assets_owner_history_idx")
    op.execute("""
ALTER TABLE generation.assets DROP CONSTRAINT uq_asset_attempt_output,
    DROP CONSTRAINT ck_asset_output_pair, DROP CONSTRAINT fk_asset_attempt_generation,
    DROP COLUMN storage_state, DROP COLUMN output_index, DROP COLUMN attempt_id
""")
    op.execute("DROP TABLE subscriptions.events")
    op.execute("DROP TABLE subscriptions.user_subscriptions")
    op.execute("DROP TABLE subscriptions.plans")
    op.execute("DROP SCHEMA subscriptions")
