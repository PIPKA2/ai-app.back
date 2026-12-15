"""Catalog (immutable DDL snapshot)."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA providers")
    op.execute("CREATE SCHEMA catalog")
    op.execute("GRANT USAGE ON SCHEMA providers TO ai_core")
    op.execute("GRANT USAGE ON SCHEMA catalog TO ai_core")
    op.execute("""
CREATE TABLE providers.providers (
    id uuid PRIMARY KEY,
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9_-]{0,62}$'),
    display_name text NOT NULL,
    enabled boolean NOT NULL DEFAULT false,
    priority integer NOT NULL DEFAULT 100,
    config jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
)
""")
    op.execute("""
CREATE TABLE catalog.models (
    id uuid PRIMARY KEY,
    slug text NOT NULL UNIQUE,
    display_name text NOT NULL,
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
)
""")
    op.execute("""
CREATE TABLE catalog.provider_models (
    id uuid PRIMARY KEY,
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    model_id uuid NOT NULL REFERENCES catalog.models(id),
    external_model_id text NOT NULL,
    operation text NOT NULL,
    input_schema jsonb NOT NULL,
    output_schema jsonb NOT NULL,
    capabilities jsonb NOT NULL DEFAULT '{}',
    enabled boolean NOT NULL DEFAULT false,
    manifest_version bigint NOT NULL CHECK (manifest_version > 0),
    UNIQUE (provider_id, external_model_id, operation),
    CONSTRAINT uq_provider_models_identity UNIQUE (id, provider_id, model_id, operation),
    CONSTRAINT uq_provider_models_provider UNIQUE (id, provider_id)
)
""")
    op.execute("""
CREATE TABLE billing.price_rules (
    id uuid PRIMARY KEY,
    model_id uuid NOT NULL REFERENCES catalog.models(id),
    operation text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    pricing jsonb NOT NULL,
    valid_from timestamptz NOT NULL,
    valid_until timestamptz,
    UNIQUE (model_id, operation, version),
    UNIQUE (id, model_id, operation),
    CHECK (valid_until IS NULL OR valid_until > valid_from)
)
""")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE providers.providers TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE catalog.models TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE catalog.provider_models TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE billing.price_rules TO ai_core")


def downgrade() -> None:
    # Destructive: disposable DB or approved rollback only.
    op.execute("DROP TABLE billing.price_rules")
    op.execute("DROP TABLE catalog.provider_models")
    op.execute("DROP TABLE catalog.models")
    op.execute("DROP TABLE providers.providers")
    op.execute("DROP SCHEMA catalog")
    op.execute("DROP SCHEMA providers")
