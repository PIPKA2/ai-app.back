"""Generation (immutable DDL snapshot)."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA generation")
    op.execute("GRANT USAGE ON SCHEMA generation TO ai_core")
    op.execute("""
CREATE TABLE generation.generations (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    model_id uuid NOT NULL REFERENCES catalog.models(id),
    operation text NOT NULL,
    requested_provider_id uuid REFERENCES providers.providers(id),
    request_payload jsonb NOT NULL,
    request_hash bytea NOT NULL,
    idempotency_key text NOT NULL,
    status text NOT NULL CHECK (status IN (
        'queued','dispatched','submitting','processing','uploading',
        'retry_wait','cancel_requested','needs_reconciliation',
        'completed','failed','cancelled','expired')),
    price_rule_id uuid NOT NULL REFERENCES billing.price_rules(id),
    quoted_price bigint NOT NULL CHECK (quoted_price >= 0),
    price_snapshot jsonb NOT NULL,
    priority integer NOT NULL DEFAULT 100,
    next_action_at timestamptz NOT NULL DEFAULT now(),
    deadline_at timestamptz NOT NULL,
    state_version bigint NOT NULL DEFAULT 0 CHECK (state_version >= 0),
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (user_id, idempotency_key),
    UNIQUE (id, user_id),
    UNIQUE (id, model_id, operation),
    FOREIGN KEY (price_rule_id, model_id, operation) REFERENCES billing.price_rules(id,
        model_id, operation)
)
""")
    op.execute("""
CREATE INDEX generations_user_history_idx
    ON generation.generations (user_id, created_at DESC, id DESC)
""")
    op.execute("""
CREATE INDEX generations_scheduling_idx
    ON generation.generations (next_action_at, priority, created_at)
    WHERE status IN ('queued','retry_wait')
""")
    op.execute("""
CREATE TABLE generation.generation_attempts (
    id uuid PRIMARY KEY,
    generation_id uuid NOT NULL REFERENCES generation.generations(id),
    model_id uuid NOT NULL,
    operation text NOT NULL,
    attempt_no integer NOT NULL CHECK (attempt_no > 0),
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    account_id uuid NOT NULL,
    provider_model_id uuid NOT NULL REFERENCES catalog.provider_models(id),
    credential_id uuid NOT NULL,
    external_task_id text,
    external_idempotency_key text NOT NULL,
    status text NOT NULL CHECK (status IN (
       'reserved','submitting','processing','uploading','unknown',
       'succeeded','failed','cancelled','aborted')),
    fence bigint NOT NULL DEFAULT 1 CHECK (fence > 0),
    worker_instance_id text,
    lease_expires_at timestamptz,
    next_poll_at timestamptz,
    estimated_cost numeric(24,8) CHECK (estimated_cost >= 0),
    actual_cost numeric(24,8) CHECK (actual_cost >= 0),
    cost_unit text,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    submitted_at timestamptz,
    finished_at timestamptz,
    UNIQUE (generation_id, attempt_no),
    UNIQUE (id, account_id),
    UNIQUE (id, generation_id),
    FOREIGN KEY (generation_id, model_id, operation) REFERENCES generation.generations(id,
        model_id, operation),
    FOREIGN KEY (provider_model_id, provider_id, model_id, operation) REFERENCES
        catalog.provider_models(id, provider_id, model_id, operation),
    UNIQUE (provider_id, external_idempotency_key),
    FOREIGN KEY (account_id, provider_id) REFERENCES providers.provider_accounts(id, provider_id),
    FOREIGN KEY (credential_id, account_id) REFERENCES security.provider_credentials(id, account_id)
)
""")
    op.execute("""
CREATE UNIQUE INDEX attempt_one_live_idx ON generation.generation_attempts (generation_id)
    WHERE status IN ('reserved','submitting','processing','uploading','unknown')
""")
    op.execute("""
CREATE UNIQUE INDEX attempt_external_id_idx ON generation.generation_attempts
    (provider_id, account_id, external_task_id) WHERE external_task_id IS NOT NULL
""")
    op.execute("""
CREATE TABLE generation.account_reservations (
    id uuid PRIMARY KEY,
    attempt_id uuid NOT NULL UNIQUE REFERENCES generation.generation_attempts(id),
    account_id uuid NOT NULL REFERENCES providers.provider_accounts(id),
    estimated_cost numeric(24,8) NOT NULL DEFAULT 0 CHECK (estimated_cost >= 0),
    cost_unit text,
    status text NOT NULL CHECK (status IN ('held','released')),
    created_at timestamptz NOT NULL DEFAULT now(),
    released_at timestamptz,
    FOREIGN KEY (attempt_id, account_id) REFERENCES generation.generation_attempts(id, account_id)
)
""")
    op.execute("""
CREATE INDEX account_reservations_held_idx ON generation.account_reservations (account_id)
    WHERE status = 'held'
""")
    op.execute("""
CREATE TABLE generation.assets (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    generation_id uuid REFERENCES generation.generations(id),
    kind text NOT NULL CHECK (kind IN ('input','image','video','thumbnail')),
    object_key text NOT NULL UNIQUE,
    content_type text NOT NULL,
    byte_size bigint NOT NULL CHECK (byte_size >= 0),
    sha256 bytea,
    metadata jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    FOREIGN KEY (generation_id, user_id) REFERENCES generation.generations(id, user_id)
)
""")
    op.execute("""
CREATE TABLE generation.generation_events (
    id uuid PRIMARY KEY,
    generation_id uuid NOT NULL REFERENCES generation.generations(id),
    attempt_id uuid REFERENCES generation.generation_attempts(id),
    event_type text NOT NULL,
    state_version bigint NOT NULL CHECK (state_version >= 0),
    payload jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (attempt_id, generation_id) REFERENCES generation.generation_attempts(id,
        generation_id),
    UNIQUE (generation_id, state_version, event_type)
)
""")
    op.execute(
        "CREATE INDEX generation_attempts_poll_idx ON generation.generation_attempts "
        "(next_poll_at, id) WHERE external_task_id IS NOT NULL AND status IN "
        "('processing','unknown')"
    )
    op.execute(
        "CREATE INDEX generation_deadline_idx ON generation.generations (deadline_at, id) WHERE "
        "status NOT IN ('completed','failed','cancelled','expired')"
    )
    op.execute(
        "CREATE INDEX generation_events_history_idx ON generation.generation_events "
        "(generation_id, created_at, id)"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE generation.generations TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE generation.generation_attempts TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE generation.account_reservations TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE generation.assets TO ai_core")
    op.execute("GRANT SELECT, INSERT ON TABLE generation.generation_events TO ai_core")


def downgrade() -> None:
    # Destructive: disposable DB or approved rollback only.
    op.execute("DROP TABLE generation.generation_events")
    op.execute("DROP TABLE generation.assets")
    op.execute("DROP TABLE generation.account_reservations")
    op.execute("DROP TABLE generation.generation_attempts")
    op.execute("DROP TABLE generation.generations")
    op.execute("DROP SCHEMA generation")
