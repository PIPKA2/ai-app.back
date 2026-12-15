"""Approve new immutable route versions without rewriting queued snapshots."""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
ALTER TABLE catalog.provider_models
    DROP CONSTRAINT provider_models_provider_id_external_model_id_operation_key,
    ADD CONSTRAINT uq_provider_model_manifest_route
        UNIQUE (provider_id, external_model_id, operation, manifest_version)
""")


def downgrade() -> None:
    # Refuse rollback if multiple approved versions now exist; do not delete history.
    op.execute("""
ALTER TABLE catalog.provider_models
    DROP CONSTRAINT uq_provider_model_manifest_route,
    ADD CONSTRAINT provider_models_provider_id_external_model_id_operation_key
        UNIQUE (provider_id, external_model_id, operation)
""")
