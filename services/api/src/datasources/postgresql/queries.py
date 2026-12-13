"""Parameterized SQL statements and typed SQLAlchemy query builders.

Repositories own execution, transactions and result mapping; migrations own DDL.
"""
from datetime import datetime
from uuid import UUID

from sqlalchemy import bindparam, func, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.sql import Select
from sqlalchemy.sql.dml import ReturningInsert, ReturningUpdate, Update
from sqlalchemy.dialects.postgresql.dml import Insert

from ...types.dataclasses.billing import LedgerCursor, WalletHold, WalletSnapshot
from ...types.dataclasses.credentials import CredentialScope
from ...types.dataclasses.subscriptions import Subscription
from ...types.dataclasses.wallet import WalletBalance
from ...types.enums.billing import HoldStatus
from .models.billing import WalletHoldModel, WalletLedgerModel, WalletModel
from .models.identity import UserAccountModel, UserAPIKeyModel
from .models.providers import AccountModelAccess, ProviderAccountModel, ProviderModel, ProviderRouteModel
from .models.security import ProviderCredentialModel
from .models.subscriptions import SubscriptionEventModel, SubscriptionPlanModel, UserSubscriptionModel


AUTHORIZE_REGISTRY_SERVICE = text("""
    SELECT 1 FROM security.service_identities s
    JOIN providers.providers p ON p.id = s.provider_id
    WHERE s.id = :service AND s.provider_id = :provider_id
      AND p.slug = :slug AND s.enabled AND s.auth_version = :auth_version
""")


LOCK_REGISTRY_PROVIDER = text("""
    SELECT p.id FROM providers.providers p
    JOIN security.service_identities s ON s.provider_id = p.id
    WHERE p.id = :provider_id AND p.slug = :slug
      AND s.id = :service AND s.enabled AND s.auth_version = :auth_version
    FOR UPDATE OF p, s
""")


LATEST_PROVIDER_MANIFEST = text("""
    SELECT manifest_version, manifest_digest FROM catalog.provider_manifests
    WHERE provider_id = :provider_id ORDER BY manifest_version DESC LIMIT 1
""")


INSERT_PROVIDER_MANIFEST = text("""
    INSERT INTO catalog.provider_manifests
        (provider_id, manifest_version, manifest_digest, manifest, discovered_by)
    VALUES (:provider_id, :version, :digest, CAST(:manifest AS jsonb), :service)
""")


GET_SERVICE_IDENTITY = text("""
    SELECT s.id, s.provider_id, p.slug, s.enabled,
           s.bootstrap_secret_hash, s.auth_version
    FROM security.service_identities s
    JOIN providers.providers p ON p.id = s.provider_id
    WHERE s.id = :service_id
""")


AUDIT_SERVICE_IDENTITY = text("""
    INSERT INTO security.audit_log
        (id, actor_type, actor_id, action, resource_type, resource_id)
    VALUES (:id, 'user', :actor, :action, 'service_identity', :resource)
""")


LOCK_PROVIDER_BY_SLUG = text("""
    SELECT id FROM providers.providers WHERE slug = :slug FOR UPDATE
""")


INSERT_SERVICE_IDENTITY = text("""
    INSERT INTO security.service_identities
        (id, provider_id, name, bootstrap_secret_hash)
    VALUES (:id, :provider, :name, :hash)
""")


ROTATE_SERVICE_SECRET = text("""
    UPDATE security.service_identities SET bootstrap_secret_hash = :hash
    WHERE id = :id RETURNING id, provider_id, auth_version
""")


SET_SERVICE_ENABLED = text("""
    UPDATE security.service_identities SET enabled = :enabled
    WHERE id = :id RETURNING id, provider_id, auth_version
""")


GET_PROVIDER_SLUG = text("""
    SELECT slug FROM providers.providers WHERE id = :id
""")


AUDIT_WALLET_ADJUSTMENT = text("""
    INSERT INTO security.audit_log
        (id, actor_type, actor_id, action, resource_type, resource_id, metadata)
    VALUES (:id, 'user', :actor, 'wallet.adjust', 'wallet', :wallet, :metadata)
""").bindparams(bindparam("metadata", type_=JSONB))


LOCK_GENERATION_CHARGE = text("""
    SELECT id, user_id, quoted_price, status FROM generation.generations
    WHERE id = :generation_id AND user_id = :user_id FOR UPDATE
""")


HAS_READY_GENERATION_OUTPUT = text("""
    SELECT EXISTS (
        SELECT 1 FROM generation.assets AS asset
        JOIN generation.generation_attempts AS attempt
          ON attempt.id = asset.attempt_id AND attempt.generation_id = asset.generation_id
        WHERE asset.generation_id = :generation_id AND asset.user_id = :user_id
          AND asset.kind IN ('image', 'video')
          AND asset.storage_state = 'ready' AND asset.deleted_at IS NULL
          AND asset.byte_size > 0
    )
""")


AUDIT_PROVIDER_ACCOUNT = text("""
    INSERT INTO security.audit_log
        (id, actor_type, actor_id, action, resource_type, resource_id)
    VALUES (:id, 'user', :actor, :action, 'provider_account', :account)
""")


def user_by_id(user_id: UUID, *, for_update: bool) -> Select[tuple[UserAccountModel]]:
    stmt = select(UserAccountModel).where(UserAccountModel.id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    return stmt


def user_by_email(email: str) -> Select[tuple[UserAccountModel]]:
    stmt = select(UserAccountModel).where(func.lower(UserAccountModel.email) == func.lower(email))
    return stmt


def user_login(email: str) -> Select[tuple[UserAccountModel]]:
    stmt = select(UserAccountModel).where(func.lower(UserAccountModel.email) == email)
    return stmt


def insert_user(*, user_id: UUID, email: str, password_hash: str) -> ReturningInsert[tuple[UUID]]:
    stmt = (
        insert(UserAccountModel)
        .values(id=user_id, email=email, password_hash=password_hash, role="user", status="active")
        .on_conflict_do_nothing(index_elements=[func.lower(UserAccountModel.email)])
        .returning(UserAccountModel.id)
    )
    return stmt


def count_active_keys(*, user_id: UUID, now: datetime) -> Select[tuple[int]]:
    stmt = select(func.count()).select_from(UserAPIKeyModel).where(
        UserAPIKeyModel.user_id == user_id,
        UserAPIKeyModel.revoked_at.is_(None),
        or_(UserAPIKeyModel.expires_at.is_(None), UserAPIKeyModel.expires_at > now),
    )
    return stmt


def find_api_key(*, digest: bytes, now: datetime) -> Select[tuple[UserAPIKeyModel]]:
    stmt = select(UserAPIKeyModel).where(
        UserAPIKeyModel.key_hash == digest,
        UserAPIKeyModel.revoked_at.is_(None),
        or_(UserAPIKeyModel.expires_at.is_(None), UserAPIKeyModel.expires_at > now),
    )
    return stmt


def revoke_api_key(*, user_id: UUID, key_id: UUID, now: datetime) -> ReturningUpdate[tuple[UUID]]:
    stmt = update(UserAPIKeyModel).where(
        UserAPIKeyModel.id == key_id, UserAPIKeyModel.user_id == user_id,
    ).values(revoked_at=func.coalesce(UserAPIKeyModel.revoked_at, now)).returning(
        UserAPIKeyModel.id,
    )
    return stmt


def wallet_by_user(user_id: UUID, *, unit: str, for_update: bool) -> Select[tuple[WalletModel]]:
    stmt = select(WalletModel).where(
        WalletModel.user_id == user_id, WalletModel.unit == unit,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return stmt


def update_wallet_balance(*, wallet: WalletSnapshot, balance: WalletBalance) -> ReturningUpdate[tuple[UUID]]:
    stmt = (update(WalletModel).where(
        WalletModel.id == wallet.id, WalletModel.user_id == wallet.user_id,
        WalletModel.version == wallet.version,
    ).values(
        available_balance=balance.available, reserved_balance=balance.reserved,
        version=WalletModel.version + 1, updated_at=func.now(),
    ).returning(WalletModel.id))
    return stmt


def ledger_by_operation(operation_key: str) -> Select[tuple[WalletLedgerModel]]:
    stmt = select(WalletLedgerModel).where(WalletLedgerModel.operation_key == operation_key)
    return stmt


def ledger_history(*, wallet_id: UUID, cursor: LedgerCursor | None, limit: int) -> Select[tuple[WalletLedgerModel]]:
    stmt = select(WalletLedgerModel).where(WalletLedgerModel.wallet_id == wallet_id)
    if cursor is not None:
        stmt = stmt.where(
            tuple_(WalletLedgerModel.created_at, WalletLedgerModel.id)
            < tuple_(cursor.created_at, cursor.id),
        )
    stmt = stmt.order_by(WalletLedgerModel.created_at.desc(), WalletLedgerModel.id.desc())
    return stmt.limit(limit)


def lock_wallet_hold(generation_id: UUID) -> Select[tuple[WalletHoldModel]]:
    stmt = select(WalletHoldModel).where(WalletHoldModel.generation_id == generation_id)
    return stmt.with_for_update()


def settle_wallet_hold(hold: WalletHold, *, at: datetime) -> ReturningUpdate[tuple[UUID]]:
    stmt = (update(WalletHoldModel).where(
        WalletHoldModel.id == hold.id, WalletHoldModel.status == HoldStatus.HELD.value,
    ).values(status=hold.status.value, captured_amount=hold.captured_amount, settled_at=at)
        .returning(WalletHoldModel.id))
    return stmt


def current_subscription(user_id: UUID, *, for_update: bool) -> Select[tuple[UserSubscriptionModel]]:
    stmt = select(UserSubscriptionModel).where(
        UserSubscriptionModel.user_id == user_id,
        UserSubscriptionModel.status.in_(("trialing", "active", "past_due")),
    )
    if for_update:
        stmt = stmt.with_for_update()
    return stmt


def subscription_by_id(subscription_id: UUID, *, for_update: bool) -> Select[tuple[UserSubscriptionModel]]:
    stmt = select(UserSubscriptionModel).where(UserSubscriptionModel.id == subscription_id)
    if for_update:
        stmt = stmt.with_for_update()
    return stmt


def subscription_plans(*, after: UUID | None, limit: int) -> Select[tuple[SubscriptionPlanModel]]:
    stmt = select(SubscriptionPlanModel).where(SubscriptionPlanModel.enabled.is_(True))
    if after is not None:
        stmt = stmt.where(SubscriptionPlanModel.id > after)
    return stmt.order_by(SubscriptionPlanModel.id).limit(limit)


def enabled_subscription_plan(plan_id: UUID) -> Select[tuple[SubscriptionPlanModel]]:
    stmt = select(SubscriptionPlanModel).where(
        SubscriptionPlanModel.id == plan_id, SubscriptionPlanModel.enabled.is_(True),
    ).with_for_update(read=True)
    return stmt


def update_subscription(subscription: Subscription, *, at: datetime) -> ReturningUpdate[tuple[UUID]]:
    stmt = update(UserSubscriptionModel).where(
        UserSubscriptionModel.id == subscription.id,
        UserSubscriptionModel.version == subscription.version - 1,
    ).values(status=subscription.status, version=subscription.version, updated_at=at)
    return stmt.returning(UserSubscriptionModel.id)


def subscription_event(operation_key: str) -> Select[tuple[SubscriptionEventModel]]:
    stmt = select(SubscriptionEventModel).where(SubscriptionEventModel.operation_key == operation_key)
    return stmt


def provider_accounts(*, provider_id: UUID, after: UUID | None, limit: int) -> Select[tuple[ProviderAccountModel]]:
    stmt = select(ProviderAccountModel).where(ProviderAccountModel.provider_id == provider_id)
    if after is not None:
        stmt = stmt.where(ProviderAccountModel.id > after)
    stmt = stmt.order_by(ProviderAccountModel.id).limit(limit)
    return stmt


def provider_id_by_slug(provider: str) -> Select[tuple[UUID]]:
    return select(ProviderModel.id).where(
        ProviderModel.slug == provider,
    )


def lock_provider_account(account_id: UUID) -> Select[tuple[ProviderAccountModel]]:
    return select(ProviderAccountModel).where(
        ProviderAccountModel.id == account_id,
    ).with_for_update()


def latest_credential_version(account_id: UUID) -> Select[tuple[int | None]]:
    return select(func.max(ProviderCredentialModel.version)).where(
        ProviderCredentialModel.account_id == account_id,
        ProviderCredentialModel.purpose == 'generation',
    )


def retire_provider_credentials(scope: CredentialScope) -> Update:
    return update(ProviderCredentialModel).where(
        ProviderCredentialModel.account_id == scope.account_id,
        ProviderCredentialModel.purpose == scope.purpose,
        ProviderCredentialModel.status == 'active',
    ).values(status='retiring')


def provider_route_for_account(*, provider_model_id: UUID, provider_id: UUID) -> Select[tuple[UUID]]:
    return select(ProviderRouteModel.id).where(
        ProviderRouteModel.id == provider_model_id,
        ProviderRouteModel.provider_id == provider_id,
    )


def upsert_account_model_access(*, account_id: UUID, provider_model_id: UUID, provider_id: UUID, enabled: bool) -> Insert:
    return insert(AccountModelAccess).values(
        account_id=account_id, provider_model_id=provider_model_id,
        provider_id=provider_id, enabled=enabled,
    ).on_conflict_do_update(
        index_elements=[AccountModelAccess.account_id, AccountModelAccess.provider_model_id],
        set_={'enabled': enabled},
    )
