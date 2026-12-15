"""Session invalidation counter for identity."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE identity.user_accounts ADD COLUMN auth_version BIGINT NOT NULL DEFAULT 0"
    )
    op.execute(
        "ALTER TABLE identity.user_accounts ADD CONSTRAINT ck_user_accounts_auth_version CHECK "
        "(auth_version >= 0)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE identity.user_accounts DROP COLUMN auth_version")
