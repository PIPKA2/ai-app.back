from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from libs.datasources.postgresql.base import Base

from ....config.constants import CREDENTIAL_ALGORITHM


class ProviderCredentialModel(Base):
    __tablename__ = "provider_credentials"
    __table_args__ = {"schema": "security"}

    id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("providers.provider_accounts.id"))
    purpose: Mapped[str] = mapped_column(Text)
    auth_type: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer)
    ciphertext: Mapped[bytes] = mapped_column(BYTEA)
    nonce: Mapped[bytes] = mapped_column(BYTEA)
    wrapped_dek: Mapped[bytes] = mapped_column(BYTEA)
    kek_id: Mapped[str] = mapped_column(Text)
    encryption_alg: Mapped[str] = mapped_column(Text, server_default=CREDENTIAL_ALGORITHM)
    status: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
