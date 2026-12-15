"""Immutable staged media receipts, not yet public assets or settlement."""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE generation.media_receipts (
            attempt_id uuid NOT NULL,
            generation_id uuid NOT NULL,
            user_id uuid NOT NULL,
            fence bigint NOT NULL CHECK (fence > 0),
            output_index integer NOT NULL CHECK (output_index BETWEEN 0 AND 15),
            object_key text NOT NULL,
            content_type text NOT NULL CHECK (content_type IN ('image/png','video/mp4')),
            byte_size bigint NOT NULL CHECK (byte_size BETWEEN 1 AND 67108864),
            sha256 bytea NOT NULL CHECK (octet_length(sha256) = 32),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (attempt_id, fence, output_index),
            FOREIGN KEY (attempt_id, generation_id) REFERENCES
                generation.generation_attempts(id, generation_id),
            FOREIGN KEY (generation_id, user_id) REFERENCES generation.generations(id, user_id)
        )
    """)
    op.execute("GRANT SELECT, INSERT ON generation.media_receipts TO ai_core")


def downgrade() -> None:
    op.execute("DROP TABLE generation.media_receipts")
