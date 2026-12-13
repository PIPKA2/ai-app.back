from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from libs.datasources.postgresql.base import Base


class UserAccountModel(Base):
    __tablename__ = "user_accounts"
    __table_args__ = (
        CheckConstraint("status IN ('active','suspended','deleted')", name="status"),
        CheckConstraint("role IN ('user','support','admin')", name="role"),
        CheckConstraint("auth_version >= 0", name="auth_version"),
        {"schema": "identity"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    role: Mapped[str] = mapped_column(Text, server_default="user")
    auth_version: Mapped[int] = mapped_column(BigInteger, server_default="0")
    display_name: Mapped[str | None] = mapped_column(Text)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


Index("user_email_unique", func.lower(UserAccountModel.email), unique=True)


class UserAPIKeyModel(Base):
    __tablename__ = "user_api_keys"
    __table_args__ = ({"schema": "identity"},)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("identity.user_accounts.id"), index=True)
    prefix: Mapped[str] = mapped_column(Text)
    key_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserLimitModel(Base):
    __tablename__ = "user_limits"
    __table_args__ = (
        CheckConstraint("max_active_generations >= 0", name="active_nonnegative"),
        CheckConstraint("max_pending_generations >= 0", name="pending_nonnegative"),
        CheckConstraint("daily_credit_limit >= 0", name="daily_nonnegative"),
        {"schema": "identity"},
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("identity.user_accounts.id"), primary_key=True)
    max_active_generations: Mapped[int] = mapped_column(Integer)
    max_pending_generations: Mapped[int] = mapped_column(Integer)
    daily_credit_limit: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserAuthEventModel(Base):
    __tablename__ = "user_auth_events"
    __table_args__ = ({"schema": "identity"},)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("identity.user_accounts.id"), index=True)
    event_type: Mapped[str] = mapped_column(Text)
    session_id: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
