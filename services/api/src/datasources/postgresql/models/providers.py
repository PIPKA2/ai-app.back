from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from libs.datasources.postgresql.base import Base


class ProviderModel(Base):
    __tablename__ = "providers"
    __table_args__ = {"schema": "providers"}

    id: Mapped[UUID] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    priority: Mapped[int] = mapped_column(Integer, server_default=text("100"))
    config: Mapped[dict[str, object]] = mapped_column(JSONB, server_default=text("'{}'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CanonicalModel(Base):
    __tablename__ = "models"
    __table_args__ = {"schema": "catalog"}

    id: Mapped[UUID] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProviderRouteModel(Base):
    __tablename__ = "provider_models"
    __table_args__ = (
        UniqueConstraint("id", "provider_id"),
        UniqueConstraint("id", "provider_id", "model_id", "operation"),
        UniqueConstraint(
            "provider_id",
            "external_model_id",
            "operation",
            "manifest_version",
            name="uq_provider_model_manifest_route",
        ),
        {"schema": "catalog"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    provider_id: Mapped[UUID] = mapped_column(ForeignKey("providers.providers.id"))
    model_id: Mapped[UUID] = mapped_column(ForeignKey("catalog.models.id"))
    external_model_id: Mapped[str] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(Text)
    input_schema: Mapped[dict[str, object]] = mapped_column(JSONB)
    output_schema: Mapped[dict[str, object]] = mapped_column(JSONB)
    capabilities: Mapped[dict[str, object]] = mapped_column(JSONB, server_default=text("'{}'"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    manifest_version: Mapped[int] = mapped_column(BigInteger)


class ProviderAccountModel(Base):
    __tablename__ = "provider_accounts"
    __table_args__ = (
        UniqueConstraint("provider_id", "label"),
        UniqueConstraint("id", "provider_id"),
        {"schema": "providers"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    provider_id: Mapped[UUID] = mapped_column(ForeignKey("providers.providers.id"))
    label: Mapped[str] = mapped_column(Text)
    external_account_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    priority: Mapped[int] = mapped_column(Integer, server_default=text("100"))
    max_concurrent_tasks: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    active_tasks: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    balance: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    reserved_balance: Mapped[Decimal] = mapped_column(Numeric(24, 8), server_default=text("0"))
    balance_unit: Mapped[str | None] = mapped_column(Text)
    balance_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    health_status: Mapped[str] = mapped_column(Text, server_default="unknown")
    last_health_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rate_limits: Mapped[dict[str, object]] = mapped_column(JSONB, server_default=text("'{}'"))
    account_metadata: Mapped[dict[str, object]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AccountModelAccess(Base):
    __tablename__ = "account_model_access"
    __table_args__ = (
        ForeignKeyConstraint(
            ["account_id", "provider_id"],
            ["providers.provider_accounts.id", "providers.provider_accounts.provider_id"],
        ),
        ForeignKeyConstraint(
            ["provider_model_id", "provider_id"],
            ["catalog.provider_models.id", "catalog.provider_models.provider_id"],
        ),
        {"schema": "providers"},
    )

    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    provider_model_id: Mapped[UUID] = mapped_column(primary_key=True)
    provider_id: Mapped[UUID] = mapped_column()
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
