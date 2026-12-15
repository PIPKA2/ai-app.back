"""Billing ledger (immutable DDL snapshot)."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE billing.user_wallets ADD CONSTRAINT uq_wallet_owner UNIQUE (id, user_id)"
    )
    op.execute("""
CREATE TABLE billing.wallet_holds (
    id uuid PRIMARY KEY,
    wallet_id uuid NOT NULL REFERENCES billing.user_wallets(id),
    generation_id uuid NOT NULL UNIQUE REFERENCES generation.generations(id),
    user_id uuid NOT NULL,
    FOREIGN KEY (wallet_id, user_id) REFERENCES billing.user_wallets(id, user_id),
    FOREIGN KEY (generation_id, user_id) REFERENCES generation.generations(id, user_id),
    amount bigint NOT NULL CHECK (amount >= 0),
    captured_amount bigint NOT NULL DEFAULT 0 CHECK (captured_amount >= 0),
    status text NOT NULL CHECK (status IN ('held','captured','released')),
    created_at timestamptz NOT NULL DEFAULT now(),
    settled_at timestamptz,
    CHECK (captured_amount <= amount)
)
""")
    op.execute("""
CREATE TABLE billing.wallet_ledger (
    id uuid PRIMARY KEY,
    wallet_id uuid NOT NULL REFERENCES billing.user_wallets(id),
    generation_id uuid REFERENCES generation.generations(id),
    user_id uuid NOT NULL,
    FOREIGN KEY (wallet_id, user_id) REFERENCES billing.user_wallets(id, user_id),
    FOREIGN KEY (generation_id, user_id) REFERENCES generation.generations(id, user_id),
    entry_type text NOT NULL CHECK (entry_type IN (
        'topup','hold','capture','release','refund','adjustment')),
    delta_available bigint NOT NULL,
    delta_reserved bigint NOT NULL,
    available_after bigint NOT NULL CHECK (available_after >= 0),
    reserved_after bigint NOT NULL CHECK (reserved_after >= 0),
    operation_key text NOT NULL UNIQUE,
    reference_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
)
""")
    op.execute(
        "CREATE INDEX wallet_ledger_history_idx ON billing.wallet_ledger (wallet_id, created_at "
        "DESC, id DESC)"
    )
    op.execute("""
CREATE TABLE billing.payment_orders (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    wallet_id uuid NOT NULL REFERENCES billing.user_wallets(id),
    payment_provider text NOT NULL,
    external_payment_id text,
    currency char(3) NOT NULL,
    amount_minor bigint NOT NULL CHECK (amount_minor > 0),
    credits bigint NOT NULL CHECK (credits > 0),
    status text NOT NULL CHECK (status IN ('pending','paid','failed','refunded')),
    created_at timestamptz NOT NULL DEFAULT now(),
    paid_at timestamptz,
    UNIQUE (payment_provider, external_payment_id),
    FOREIGN KEY (wallet_id, user_id) REFERENCES billing.user_wallets(id, user_id)
)
""")
    op.execute(
        "CREATE INDEX wallet_holds_wallet_idx ON billing.wallet_holds (wallet_id) WHERE status "
        "= 'held'"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE billing.wallet_holds TO ai_core")
    op.execute("GRANT SELECT, INSERT ON TABLE billing.wallet_ledger TO ai_core")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE billing.payment_orders TO ai_core")


def downgrade() -> None:
    # Destructive: disposable DB or approved rollback only.
    op.execute("DROP TABLE billing.payment_orders")
    op.execute("DROP TABLE billing.wallet_ledger")
    op.execute("DROP TABLE billing.wallet_holds")
    op.execute("ALTER TABLE billing.user_wallets DROP CONSTRAINT uq_wallet_owner")
