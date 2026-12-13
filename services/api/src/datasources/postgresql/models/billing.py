from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from libs.datasources.postgresql.base import Base


class WalletModel(Base):
    __tablename__ = "user_wallets"
    __table_args__ = (
        UniqueConstraint("user_id", "unit"),
        UniqueConstraint("id", "user_id", name="uq_wallet_owner"),
        CheckConstraint("available_balance >= 0", name="available_nonnegative"),
        CheckConstraint("reserved_balance >= 0", name="reserved_nonnegative"),
        CheckConstraint("version >= 0", name="version_nonnegative"),
        {"schema": "billing"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("identity.user_accounts.id"))
    unit: Mapped[str] = mapped_column(Text, server_default="CREDIT")
    available_balance: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    reserved_balance: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WalletHoldModel(Base):
    __tablename__ = "wallet_holds"
    __table_args__ = (
        ForeignKeyConstraint(["wallet_id", "user_id"],
                             ["billing.user_wallets.id", "billing.user_wallets.user_id"]),
        {"schema": "billing"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("billing.user_wallets.id"))
    user_id: Mapped[UUID]
    # Generation ORM coverage is deferred; migration owns the composite foreign key.
    generation_id: Mapped[UUID] = mapped_column(unique=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    captured_amount: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WalletLedgerModel(Base):
    __tablename__ = "wallet_ledger"
    __table_args__ = (
        ForeignKeyConstraint(["wallet_id", "user_id"],
                             ["billing.user_wallets.id", "billing.user_wallets.user_id"]),
        {"schema": "billing"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("billing.user_wallets.id"))
    user_id: Mapped[UUID]
    generation_id: Mapped[UUID | None]
    entry_type: Mapped[str] = mapped_column(Text)
    delta_available: Mapped[int] = mapped_column(BigInteger)
    delta_reserved: Mapped[int] = mapped_column(BigInteger)
    available_after: Mapped[int] = mapped_column(BigInteger)
    reserved_after: Mapped[int] = mapped_column(BigInteger)
    operation_key: Mapped[str] = mapped_column(Text, unique=True)
    reference_id: Mapped[UUID | None]
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("identity.user_accounts.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
