"""Immutable discovered manifests; discovery never approves catalog routes."""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE catalog.provider_manifests (
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    manifest_version bigint NOT NULL CHECK (manifest_version > 0),
    manifest_digest text NOT NULL CHECK (manifest_digest ~ '^[0-9a-f]{64}$'),
    manifest jsonb NOT NULL,
    discovered_by uuid NOT NULL REFERENCES security.service_identities(id),
    discovered_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (provider_id, manifest_version)
)
""")
    op.execute("GRANT SELECT, INSERT ON TABLE catalog.provider_manifests TO ai_core")


def downgrade() -> None:
    op.execute("DROP TABLE catalog.provider_manifests")
