from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ai_postgresql.base import Base


class WalletModel(Base):
    __tablename__ = "user_wallets"
    __table_args__ = (
        UniqueConstraint("user_id", "unit"),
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
