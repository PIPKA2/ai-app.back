"""Persist service ownership of attempt claims before credential delivery."""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
ALTER TABLE security.service_identities
    ADD CONSTRAINT uq_service_identity_provider UNIQUE (id, provider_id)
""")
    op.execute("""
ALTER TABLE generation.generation_attempts
    ADD COLUMN worker_service_id uuid,
    ADD COLUMN worker_auth_version bigint,
    ADD CONSTRAINT fk_attempt_worker_service_provider
        FOREIGN KEY (worker_service_id, provider_id)
        REFERENCES security.service_identities(id, provider_id),
    ADD CONSTRAINT ck_attempt_service_claim CHECK (
        (worker_service_id IS NULL AND worker_auth_version IS NULL)
        OR (worker_service_id IS NOT NULL AND worker_auth_version IS NOT NULL
            AND worker_auth_version BETWEEN 1 AND 9007199254740991
            AND worker_instance_id IS NOT NULL AND lease_expires_at IS NOT NULL)
    )
""")


def downgrade() -> None:
    op.execute("""
ALTER TABLE generation.generation_attempts
    DROP CONSTRAINT ck_attempt_service_claim,
    DROP CONSTRAINT fk_attempt_worker_service_provider,
    DROP COLUMN worker_auth_version,
    DROP COLUMN worker_service_id
""")
    op.execute(
        "ALTER TABLE security.service_identities DROP CONSTRAINT uq_service_identity_provider"
    )
