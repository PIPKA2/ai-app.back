"""Dedicated fenced media acquisition, separate from polling."""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE generation.generation_attempts ADD COLUMN media_claimed_at timestamptz")
    op.execute("""
        CREATE INDEX generation_media_due_idx
        ON generation.generation_attempts (provider_id, lease_expires_at, id)
        WHERE status = 'uploading' AND external_task_id IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP INDEX generation.generation_media_due_idx")
    op.execute("ALTER TABLE generation.generation_attempts DROP COLUMN media_claimed_at")
