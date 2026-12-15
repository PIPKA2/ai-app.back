"""Invalidate service sessions when bootstrap or authorization changes."""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE security.service_identities ADD COLUMN auth_version bigint NOT NULL "
        "DEFAULT 1 CHECK (auth_version BETWEEN 1 AND 9007199254740991)"
    )
    op.execute("""
CREATE FUNCTION security.bump_service_auth_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.bootstrap_secret_hash IS DISTINCT FROM OLD.bootstrap_secret_hash
       OR NEW.enabled IS DISTINCT FROM OLD.enabled
       OR NEW.workload_subject IS DISTINCT FROM OLD.workload_subject
       OR NEW.provider_id IS DISTINCT FROM OLD.provider_id THEN
        NEW.auth_version := OLD.auth_version + 1;
    ELSIF NEW.auth_version < OLD.auth_version THEN
        RAISE EXCEPTION 'Service auth version cannot decrease';
    END IF;
    RETURN NEW;
END;
$$
""")
    op.execute("""
CREATE TRIGGER service_auth_version_change BEFORE UPDATE ON security.service_identities
FOR EACH ROW EXECUTE FUNCTION security.bump_service_auth_version()
""")


def downgrade() -> None:
    op.execute("DROP TRIGGER service_auth_version_change ON security.service_identities")
    op.execute("DROP FUNCTION security.bump_service_auth_version()")
    op.execute("ALTER TABLE security.service_identities DROP COLUMN auth_version")
