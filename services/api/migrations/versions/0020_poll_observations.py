"""Fenced poll claims and immutable normalized receipts."""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE generation.generation_attempts ADD COLUMN poll_claimed_at timestamptz")
    op.execute("""
CREATE TABLE generation.poll_observations (
    attempt_id uuid NOT NULL REFERENCES generation.generation_attempts(id),
    fence bigint NOT NULL CHECK (fence > 0),
    state text NOT NULL CHECK (state IN ('processing','succeeded','failed','cancelled','unknown')),
    result_count integer NOT NULL CHECK (result_count BETWEEN 0 AND 16),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (attempt_id, fence),
    CHECK ((state = 'succeeded') = (result_count > 0))
)
""")
    op.execute("GRANT SELECT, INSERT ON generation.poll_observations TO ai_core")


def downgrade() -> None:
    op.execute("DROP TABLE generation.poll_observations")
    op.execute("ALTER TABLE generation.generation_attempts DROP COLUMN poll_claimed_at")
