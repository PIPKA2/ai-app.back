"""Parameterized SQL statements and typed SQLAlchemy query builders.

Repositories own execution, transactions and result mapping; migrations own DDL.
"""

from datetime import datetime
from types import MappingProxyType
from uuid import UUID

from sqlalchemy import bindparam, func, literal, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.dialects.postgresql.dml import Insert
from sqlalchemy.sql import Select
from sqlalchemy.sql.dml import ReturningInsert, ReturningUpdate, Update

from ...types.dataclasses.billing import LedgerCursor, WalletHold, WalletSnapshot
from ...types.dataclasses.credentials import CredentialScope
from ...types.dataclasses.subscriptions import Subscription
from ...types.dataclasses.wallet import WalletBalance
from ...types.enums.billing import HoldStatus
from ...types.enums.catalog_admin import CatalogResource
from .models.billing import WalletHoldModel, WalletLedgerModel, WalletModel
from .models.identity import UserAccountModel, UserAPIKeyModel
from .models.providers import (
    AccountModelAccess,
    ProviderAccountModel,
    ProviderModel,
    ProviderRouteModel,
)
from .models.security import ProviderCredentialModel
from .models.subscriptions import (
    SubscriptionEventModel,
    SubscriptionPlanModel,
    UserSubscriptionModel,
)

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
    stmt = (
        select(func.count())
        .select_from(UserAPIKeyModel)
        .where(
            UserAPIKeyModel.user_id == user_id,
            UserAPIKeyModel.revoked_at.is_(None),
            or_(UserAPIKeyModel.expires_at.is_(None), UserAPIKeyModel.expires_at > now),
        )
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
    stmt = (
        update(UserAPIKeyModel)
        .where(
            UserAPIKeyModel.id == key_id,
            UserAPIKeyModel.user_id == user_id,
        )
        .values(revoked_at=func.coalesce(UserAPIKeyModel.revoked_at, now))
        .returning(
            UserAPIKeyModel.id,
        )
    )
    return stmt


def wallet_by_user(user_id: UUID, *, unit: str, for_update: bool) -> Select[tuple[WalletModel]]:
    stmt = select(WalletModel).where(
        WalletModel.user_id == user_id,
        WalletModel.unit == unit,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return stmt


def update_wallet_balance(
    *, wallet: WalletSnapshot, balance: WalletBalance
) -> ReturningUpdate[tuple[UUID]]:
    stmt = (
        update(WalletModel)
        .where(
            WalletModel.id == wallet.id,
            WalletModel.user_id == wallet.user_id,
            WalletModel.version == wallet.version,
        )
        .values(
            available_balance=balance.available,
            reserved_balance=balance.reserved,
            version=WalletModel.version + 1,
            updated_at=func.now(),
        )
        .returning(WalletModel.id)
    )
    return stmt


def ledger_by_operation(operation_key: str) -> Select[tuple[WalletLedgerModel]]:
    stmt = select(WalletLedgerModel).where(WalletLedgerModel.operation_key == operation_key)
    return stmt


def ledger_history(
    *, wallet_id: UUID, cursor: LedgerCursor | None, limit: int
) -> Select[tuple[WalletLedgerModel]]:
    stmt = select(WalletLedgerModel).where(WalletLedgerModel.wallet_id == wallet_id)
    if cursor is not None:
        stmt = stmt.where(
            tuple_(WalletLedgerModel.created_at, WalletLedgerModel.id)
            < tuple_(literal(cursor.created_at), literal(cursor.id)),
        )
    stmt = stmt.order_by(WalletLedgerModel.created_at.desc(), WalletLedgerModel.id.desc())
    return stmt.limit(limit)


def lock_wallet_hold(generation_id: UUID) -> Select[tuple[WalletHoldModel]]:
    stmt = select(WalletHoldModel).where(WalletHoldModel.generation_id == generation_id)
    return stmt.with_for_update()


def settle_wallet_hold(hold: WalletHold, *, at: datetime) -> ReturningUpdate[tuple[UUID]]:
    stmt = (
        update(WalletHoldModel)
        .where(
            WalletHoldModel.id == hold.id,
            WalletHoldModel.status == HoldStatus.HELD.value,
        )
        .values(status=hold.status.value, captured_amount=hold.captured_amount, settled_at=at)
        .returning(WalletHoldModel.id)
    )
    return stmt


def current_subscription(
    user_id: UUID, *, for_update: bool
) -> Select[tuple[UserSubscriptionModel]]:
    stmt = select(UserSubscriptionModel).where(
        UserSubscriptionModel.user_id == user_id,
        UserSubscriptionModel.status.in_(("trialing", "active", "past_due")),
    )
    if for_update:
        stmt = stmt.with_for_update()
    return stmt


def subscription_by_id(
    subscription_id: UUID, *, for_update: bool
) -> Select[tuple[UserSubscriptionModel]]:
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
    stmt = (
        select(SubscriptionPlanModel)
        .where(
            SubscriptionPlanModel.id == plan_id,
            SubscriptionPlanModel.enabled.is_(True),
        )
        .with_for_update(read=True)
    )
    return stmt


def update_subscription(
    subscription: Subscription, *, at: datetime
) -> ReturningUpdate[tuple[UUID]]:
    stmt = (
        update(UserSubscriptionModel)
        .where(
            UserSubscriptionModel.id == subscription.id,
            UserSubscriptionModel.version == subscription.version - 1,
        )
        .values(status=subscription.status, version=subscription.version, updated_at=at)
    )
    return stmt.returning(UserSubscriptionModel.id)


def subscription_event(operation_key: str) -> Select[tuple[SubscriptionEventModel]]:
    stmt = select(SubscriptionEventModel).where(
        SubscriptionEventModel.operation_key == operation_key
    )
    return stmt


def provider_accounts(
    *, provider_id: UUID, after: UUID | None, limit: int
) -> Select[tuple[ProviderAccountModel]]:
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
    return (
        select(ProviderAccountModel)
        .where(
            ProviderAccountModel.id == account_id,
        )
        .with_for_update()
    )


def latest_credential_version(account_id: UUID) -> Select[tuple[int]]:
    return select(func.max(ProviderCredentialModel.version)).where(
        ProviderCredentialModel.account_id == account_id,
        ProviderCredentialModel.purpose == "generation",
    )


def retire_provider_credentials(scope: CredentialScope) -> Update:
    return (
        update(ProviderCredentialModel)
        .where(
            ProviderCredentialModel.account_id == scope.account_id,
            ProviderCredentialModel.purpose == scope.purpose,
            ProviderCredentialModel.status == "active",
        )
        .values(status="retiring")
    )


def provider_route_for_account(
    *, provider_model_id: UUID, provider_id: UUID
) -> Select[tuple[UUID]]:
    return select(ProviderRouteModel.id).where(
        ProviderRouteModel.id == provider_model_id,
        ProviderRouteModel.provider_id == provider_id,
    )


def upsert_account_model_access(
    *, account_id: UUID, provider_model_id: UUID, provider_id: UUID, enabled: bool
) -> Insert:
    return (
        insert(AccountModelAccess)
        .values(
            account_id=account_id,
            provider_model_id=provider_model_id,
            provider_id=provider_id,
            enabled=enabled,
        )
        .on_conflict_do_update(
            index_elements=[AccountModelAccess.account_id, AccountModelAccess.provider_model_id],
            set_={"enabled": enabled},
        )
    )


# The attempt is the only source of account/credential identity. No caller-
# supplied account ID, credential ID, or version participates in this query.
AUTHORIZE_ATTEMPT_CREDENTIAL = text("""
    SELECT c.id, c.account_id, c.purpose, c.auth_type, c.version,
           c.ciphertext, c.nonce, c.wrapped_dek, c.kek_id,
           pm.manifest_version, manifest.manifest_digest
    FROM generation.generation_attempts AS a
    JOIN generation.generations AS g ON g.id = a.generation_id
    JOIN providers.providers AS p ON p.id = a.provider_id
    JOIN security.service_identities AS s ON s.id = a.worker_service_id
        AND s.provider_id = a.provider_id
    JOIN providers.provider_accounts AS pa ON pa.id = a.account_id
        AND pa.provider_id = a.provider_id
    JOIN security.provider_credentials AS c ON c.id = a.credential_id
        AND c.account_id = a.account_id
    JOIN catalog.provider_models AS pm ON pm.id = a.provider_model_id
        AND pm.provider_id = a.provider_id
    JOIN catalog.models AS cm ON cm.id = a.model_id
    JOIN catalog.provider_manifests AS manifest ON manifest.provider_id = a.provider_id
        AND manifest.manifest_version = pm.manifest_version
    JOIN providers.account_model_access AS ma ON ma.account_id = a.account_id
        AND ma.provider_model_id = a.provider_model_id AND ma.provider_id = a.provider_id
    JOIN generation.account_reservations AS res ON res.attempt_id = a.id
        AND res.account_id = a.account_id
    JOIN billing.wallet_holds h ON h.generation_id = a.generation_id
    WHERE a.id = :attempt_id AND a.provider_id = :provider_id AND p.slug = :provider
      AND a.worker_service_id = :service_id AND s.enabled
      AND s.auth_version = :auth_version AND a.worker_auth_version = :auth_version
      AND a.worker_instance_id = :instance_id AND a.fence = :fence
      AND a.lease_expires_at > clock_timestamp() AND res.status = 'held' AND h.status = 'held'
      AND p.enabled AND c.purpose = 'generation' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND (
        (:phase = 'submit' AND a.status = 'submitting' AND g.status = 'submitting'
         AND a.external_task_id IS NULL AND g.deadline_at > clock_timestamp()
         AND pa.status = 'active' AND pa.health_status = 'healthy' AND c.status = 'active'
         AND pm.enabled AND cm.enabled AND ma.enabled)
        OR
        (:phase = 'media' AND a.status = 'uploading' AND g.status = 'uploading'
         AND a.media_claimed_at IS NOT NULL AND a.external_task_id IS NOT NULL
         AND pa.status IN ('active', 'draining') AND c.status IN ('active', 'retiring')
         AND EXISTS (SELECT 1 FROM generation.poll_observations obs
                     WHERE obs.attempt_id = a.id AND obs.state = 'succeeded'))
        OR
        (:phase IN ('poll', 'cancel') AND (:phase <> 'poll' OR a.poll_claimed_at IS NOT NULL)
            AND a.status IN ('processing', 'unknown')
         AND a.external_task_id IS NOT NULL AND pa.status IN ('active', 'draining')
         AND c.status IN ('active', 'retiring')
         AND ((:phase = 'poll' AND g.status IN ('processing', 'cancel_requested',
             'needs_reconciliation'))
              OR (:phase = 'cancel' AND g.status = 'cancel_requested')))
      )
    FOR SHARE OF a, g, p, s, pa, c, pm, cm, ma, res, h
""")


AUDIT_ATTEMPT_CREDENTIAL = text("""
    INSERT INTO security.audit_log
        (id, actor_type, actor_id, action, resource_type, resource_id, metadata)
    VALUES (:id, 'service', :actor, :action, 'generation_attempt', :attempt, :metadata)
""").bindparams(bindparam("metadata", type_=JSONB))


# Generation admission: discovered manifests alone never authorize a route.
GENERATION_CATALOG = text("""
    SELECT r.id, m.id AS model_id, m.slug AS model_slug, m.display_name AS model_name,
           p.id AS provider_id, p.slug AS provider, p.display_name AS provider_name,
           r.operation, d.manifest_digest, r.input_schema,
           b.id AS price_rule_id, b.version AS price_version, b.pricing, b.valid_until
    FROM catalog.provider_models r
    JOIN catalog.models m ON m.id = r.model_id
    JOIN providers.providers p ON p.id = r.provider_id
    JOIN catalog.provider_manifests d ON d.provider_id = p.id AND d.manifest_version =
        r.manifest_version
    JOIN billing.price_rules b ON b.model_id = m.id AND b.operation = r.operation
    WHERE m.enabled AND p.enabled AND r.enabled
      AND r.operation IN ('text-to-image', 'text-to-video')
      AND b.valid_from <= :at AND (b.valid_until IS NULL OR b.valid_until > :at)
      AND (CAST(:model AS text) IS NULL OR m.slug = :model)
      AND (CAST(:operation AS text) IS NULL OR r.operation = :operation)
      AND (CAST(:provider AS text) IS NULL OR p.slug = :provider)
      AND EXISTS (
          SELECT 1 FROM jsonb_array_elements(d.manifest->'models') AS capability(value)
          WHERE capability.value->>'external_model_id' = r.external_model_id
            AND capability.value->>'operation' = r.operation
            AND capability.value->'input_schema' = r.input_schema
            AND capability.value->'output_schema' = r.output_schema
      )
      AND EXISTS (
          SELECT 1 FROM providers.account_model_access a
          JOIN providers.provider_accounts pa ON pa.id = a.account_id AND pa.provider_id =
              a.provider_id
          JOIN security.provider_credentials c ON c.account_id = pa.id
          WHERE a.provider_model_id = r.id AND a.provider_id = p.id AND a.enabled
            AND pa.status = 'active' AND c.status = 'active' AND c.purpose = 'generation'
            AND (c.expires_at IS NULL OR c.expires_at > :at)
      )
    ORDER BY m.slug, r.operation, p.priority, p.slug, r.id, b.version
    LIMIT :limit
""")

GENERATION_BY_KEY = text("""
    SELECT id, user_id, model_id, operation, requested_provider_id, price_rule_id,
           quoted_price, status, created_at, deadline_at, request_hash, state_version, error_code
    FROM generation.generations WHERE user_id = :user_id AND idempotency_key = :key
""")

GENERATION_BY_ID = text("""
    SELECT id, user_id, model_id, operation, requested_provider_id, price_rule_id,
           quoted_price, status, created_at, deadline_at, request_hash, state_version, error_code
    FROM generation.generations WHERE user_id = :user_id AND id = :id
""")

GENERATION_HISTORY = text("""
    SELECT id, user_id, model_id, operation, requested_provider_id, price_rule_id,
           quoted_price, status, created_at, deadline_at, request_hash, state_version, error_code
    FROM generation.generations
    WHERE user_id = :user_id AND (CAST(:before_at AS timestamptz) IS NULL
        OR (created_at, id) < (:before_at, :before_id))
    ORDER BY created_at DESC, id DESC LIMIT :limit
""")

GENERATION_LIMITS = text("""
    SELECT max_pending_generations, daily_credit_limit FROM identity.user_limits WHERE
        user_id = :user_id FOR UPDATE
""")

GENERATION_USAGE = text("""
    SELECT count(*) FILTER (WHERE status NOT IN ('completed','failed','cancelled','expired'))
        AS pending,
           coalesce(sum(quoted_price) FILTER (WHERE created_at >= :day_start), 0) AS daily
    FROM generation.generations WHERE user_id = :user_id
      AND (status NOT IN ('completed','failed','cancelled','expired') OR created_at >= :day_start)
""")

INSERT_GENERATION = text("""
    INSERT INTO generation.generations
       (id, user_id, model_id, operation, requested_provider_id, request_payload, request_hash,
        idempotency_key, status, price_rule_id, quoted_price, price_snapshot, created_at,
        updated_at, next_action_at, deadline_at)
    VALUES (:id, :user_id, :model_id, :operation, :requested_provider_id, :payload, :request_hash,
        :key, 'queued', :price_rule_id, :credits, :price_snapshot, :at, :at, :at, :deadline_at)
""").bindparams(bindparam("payload", type_=JSONB), bindparam("price_snapshot", type_=JSONB))

INSERT_GENERATION_CREATED_EVENT = text("""
    INSERT INTO generation.generation_events (id, generation_id, event_type, state_version, payload)
    VALUES (:id, :generation_id, 'generation.created', 0, :payload)
""").bindparams(bindparam("payload", type_=JSONB))

INSERT_GENERATION_CREATED_OUTBOX = text("""
    INSERT INTO integration.outbox (id, event_type, aggregate_id, exchange_name, routing_key,
        payload)
    VALUES (:id, 'generation.created', :generation_id, 'generation.events.v1',
        'generation.created', :payload)
""").bindparams(bindparam("payload", type_=JSONB))


# Catalog administration: fixed table targets, never interpolated identifiers.
INSERT_CATALOG_PROVIDER = text("""
    INSERT INTO providers.providers (id, slug, display_name, enabled)
    VALUES (:id, :slug, :name, false) RETURNING id, enabled
""")
INSERT_CATALOG_MODEL = text("""
    INSERT INTO catalog.models (id, slug, display_name, enabled)
    VALUES (:id, :slug, :name, false) RETURNING id, enabled
""")
SET_CATALOG_PROVIDER_ENABLED = text("""
    UPDATE providers.providers SET enabled = :enabled, updated_at = clock_timestamp()
    WHERE id = :id RETURNING id, enabled
""")
SET_CATALOG_MODEL_ENABLED = text("""
    UPDATE catalog.models SET enabled = :enabled WHERE id = :id RETURNING id, enabled
""")
SET_CATALOG_ROUTE_ENABLED = text("""
    UPDATE catalog.provider_models SET enabled = :enabled WHERE id = :id RETURNING id, enabled
""")
CATALOG_CREATE_STATEMENTS = MappingProxyType(
    {
        CatalogResource.PROVIDER: INSERT_CATALOG_PROVIDER,
        CatalogResource.MODEL: INSERT_CATALOG_MODEL,
    }
)
CATALOG_ENABLED_STATEMENTS = MappingProxyType(
    {
        CatalogResource.PROVIDER: SET_CATALOG_PROVIDER_ENABLED,
        CatalogResource.MODEL: SET_CATALOG_MODEL_ENABLED,
        CatalogResource.ROUTE: SET_CATALOG_ROUTE_ENABLED,
    }
)
LOCK_CATALOG_MODEL = text("""
    SELECT id FROM catalog.models WHERE id = :id FOR UPDATE
""")
LOCK_CATALOG_PROVIDER = text("""
    SELECT id FROM providers.providers WHERE id = :id FOR UPDATE
""")
CATALOG_MANIFEST = text("""
    SELECT manifest FROM catalog.provider_manifests
    WHERE provider_id = :provider_id AND manifest_version = :version
""")
INSERT_CATALOG_ROUTE = text("""
    INSERT INTO catalog.provider_models
        (id, provider_id, model_id, external_model_id, operation, input_schema,
         output_schema, capabilities, manifest_version, enabled)
    VALUES (:id, :provider_id, :model_id, :external_model_id, :operation, :input_schema,
            :output_schema, :capabilities, :version, false)
    RETURNING id, enabled
""").bindparams(
    bindparam("input_schema", type_=JSONB),
    bindparam("output_schema", type_=JSONB),
    bindparam("capabilities", type_=JSONB),
)
CATALOG_PRICE_CLOCK = text("SELECT clock_timestamp()")
CATALOG_PRICE_WINDOWS = text("""
    SELECT id, version, pricing, valid_from, valid_until FROM billing.price_rules
    WHERE model_id = :model_id AND operation = :operation
    ORDER BY version DESC LIMIT 1 FOR UPDATE
""")
CATALOG_PRICE_OPEN_WINDOWS = text("""
    SELECT id, version, pricing, valid_from, valid_until FROM billing.price_rules
    WHERE model_id = :model_id AND operation = :operation
      AND (valid_until IS NULL OR valid_until > :at)
    ORDER BY version DESC LIMIT 2 FOR UPDATE
""")
CLOSE_CATALOG_PRICE = text("""
    UPDATE billing.price_rules SET valid_until = :at WHERE id = :id
""")
INSERT_CATALOG_PRICE = text("""
    INSERT INTO billing.price_rules (id, model_id, operation, version, pricing, valid_from)
    VALUES (:id, :model_id, :operation, :version, :pricing, :at)
""").bindparams(bindparam("pricing", type_=JSONB))
AUDIT_CATALOG = text("""
    INSERT INTO security.audit_log (id, actor_type, actor_id, action, resource_type, resource_id)
    VALUES (:id, 'user', :actor, :action, :resource_type, :resource_id)
""")

# Dispatcher: only immutable quoted route IDs, no repricing, no plaintext credentials.
DISPATCH_DUE = text("""
    SELECT id FROM generation.generations
    WHERE status = 'queued' AND next_action_at <= clock_timestamp()
      AND deadline_at > clock_timestamp()
    ORDER BY priority, next_action_at, created_at, id LIMIT :limit
""")

_DISPATCH_ROUTE_SELECT = """
    SELECT r.id, p.id AS provider_id, p.slug AS provider, d.manifest_digest,
           r.external_model_id, r.manifest_version, c.estimated_cost, c.cost_unit,
           lim.max_active_tasks
    FROM generation.generations g
    JOIN catalog.models m ON m.id = g.model_id
    JOIN catalog.provider_models r ON r.model_id = g.model_id AND r.operation = g.operation
    JOIN providers.providers p ON p.id = r.provider_id
    JOIN catalog.provider_manifests d ON d.provider_id = p.id AND d.manifest_version =
        r.manifest_version
    JOIN catalog.route_dispatch_costs c ON c.route_id = r.id
    JOIN providers.dispatch_limits lim ON lim.provider_id = p.id
    WHERE g.id = :generation_id AND m.enabled AND r.enabled AND p.enabled
      AND p.config = '{}'::jsonb
      AND (g.requested_provider_id IS NULL OR g.requested_provider_id = p.id)
      AND g.price_snapshot->'routes' @> jsonb_build_array(jsonb_build_object(
          'id', r.id::text, 'manifest_digest', d.manifest_digest))
"""
DISPATCH_ROUTES = text(
    _DISPATCH_ROUTE_SELECT
    + """
    ORDER BY p.priority, p.slug, r.id LIMIT :limit
"""
)
DISPATCH_LOCK_ROUTE = text(
    _DISPATCH_ROUTE_SELECT
    + """
    AND r.id = :route_id AND d.manifest_digest = :digest
    FOR SHARE OF r, m, c, lim
"""
)
DISPATCH_LOCK_GENERATION = text("""
    SELECT id, model_id, operation, request_payload, state_version
    FROM generation.generations g
    WHERE id = :generation_id AND status = 'queued'
      AND next_action_at <= clock_timestamp() AND deadline_at > clock_timestamp()
      AND NOT EXISTS (SELECT 1 FROM generation.generation_attempts a WHERE a.generation_id = g.id)
      AND EXISTS (SELECT 1 FROM billing.wallet_holds h WHERE h.generation_id = g.id
          AND h.status = 'held' AND h.amount = g.quoted_price)
    FOR UPDATE OF g SKIP LOCKED
""")
DISPATCH_LOCK_PROVIDER = text("""
    SELECT id FROM providers.providers WHERE id = :provider_id AND enabled
    FOR UPDATE SKIP LOCKED
""")
DISPATCH_PROVIDER_USAGE = text("""
    SELECT count(*) FROM generation.account_reservations res
    JOIN providers.provider_accounts a ON a.id = res.account_id
    WHERE a.provider_id = :provider_id AND res.status = 'held'
""")
DISPATCH_SELECT_ACCOUNT = text("""
    SELECT a.id, c.id AS credential_id
    FROM providers.provider_accounts a
    JOIN providers.account_model_access ma ON ma.account_id = a.id AND ma.provider_id =
        a.provider_id
    JOIN security.provider_credentials c ON c.account_id = a.id AND c.purpose = 'generation'
    WHERE a.provider_id = :provider_id AND ma.provider_model_id = :route_id AND ma.enabled
      AND a.status = 'active' AND a.health_status = 'healthy'
      AND a.last_health_at BETWEEN clock_timestamp() - make_interval(secs => :fresh_seconds)
          AND clock_timestamp()
      AND a.balance_checked_at BETWEEN clock_timestamp() - make_interval(secs =>
          :fresh_seconds) AND clock_timestamp()
      AND a.rate_limits = '{}'::jsonb
      AND a.active_tasks < a.max_concurrent_tasks
      AND a.balance_unit = :cost_unit AND a.balance <> 'NaN'::numeric
      AND a.reserved_balance <> 'NaN'::numeric AND a.balance - a.reserved_balance >= :cost
      AND (a.cooldown_until IS NULL OR a.cooldown_until <= clock_timestamp())
      AND c.status = 'active' AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
    ORDER BY a.active_tasks::numeric / a.max_concurrent_tasks, a.priority,
             a.last_assigned_at NULLS FIRST, a.id
    LIMIT 1 FOR UPDATE OF a, ma, c SKIP LOCKED
""")
DISPATCH_RESERVE_ACCOUNT = text("""
    UPDATE providers.provider_accounts SET active_tasks = active_tasks + 1,
        reserved_balance = reserved_balance + :cost, last_assigned_at = clock_timestamp(),
            updated_at = clock_timestamp()
    WHERE id = :account_id AND active_tasks < max_concurrent_tasks
      AND balance - reserved_balance >= :cost RETURNING id
""")
DISPATCH_INSERT_ATTEMPT = text("""
    INSERT INTO generation.generation_attempts
        (id, generation_id, model_id, operation, attempt_no, provider_id, account_id,
         provider_model_id, credential_id, external_idempotency_key, status, estimated_cost,
             cost_unit)
    VALUES (:attempt_id, :generation_id, :model_id, :operation, 1, :provider_id, :account_id,
        :route_id, :credential_id, :external_key, 'reserved', :cost, :cost_unit)
""")
DISPATCH_INSERT_RESERVATION = text("""
    INSERT INTO generation.account_reservations (id, attempt_id, account_id, estimated_cost,
        cost_unit, status)
    VALUES (:reservation_id, :attempt_id, :account_id, :cost, :cost_unit, 'held')
""")
DISPATCH_UPDATE_GENERATION = text("""
    UPDATE generation.generations SET status = 'dispatched', state_version = state_version + 1,
        updated_at = clock_timestamp()
    WHERE id = :generation_id AND status = 'queued' AND state_version = :state_version
        AND deadline_at > clock_timestamp()
    RETURNING state_version
""")
DISPATCH_DEFER = text("""
    UPDATE generation.generations SET next_action_at = clock_timestamp() + make_interval(secs
        => :delay),
        updated_at = clock_timestamp()
    WHERE id IN (SELECT id FROM generation.generations WHERE id = :generation_id
        AND status = 'queued' AND next_action_at <= clock_timestamp()
        AND deadline_at > clock_timestamp() FOR UPDATE SKIP LOCKED)
""")
DISPATCH_EVENT = text("""
    INSERT INTO generation.generation_events (id, generation_id, attempt_id, event_type,
        state_version, payload)
    VALUES (:id, :generation_id, :attempt_id, 'generation.dispatched', :state_version, :payload)
""").bindparams(bindparam("payload", type_=JSONB))
DISPATCH_OUTBOX = text("""
    INSERT INTO integration.outbox (id, event_type, aggregate_id, exchange_name, routing_key,
        payload)
    VALUES (:id, :event_type, :generation_id, :exchange, :routing_key, :payload)
""").bindparams(bindparam("payload", type_=JSONB))


# Outbox: claim exactly one row per short transaction. The DB clock is authoritative.
OUTBOX_CLAIM = text("""
    WITH candidate AS (
        SELECT id FROM integration.outbox
        WHERE published_at IS NULL AND available_at <= clock_timestamp()
          AND (lease_until IS NULL OR lease_until <= clock_timestamp())
        ORDER BY available_at, created_at, id
        LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    UPDATE integration.outbox AS o
    SET lease_token = :token,
        lease_until = clock_timestamp() + make_interval(secs => :lease_seconds),
        publish_attempts = LEAST(o.publish_attempts::bigint + 1, 2147483647)::integer
    FROM candidate WHERE o.id = candidate.id
    RETURNING o.id, o.aggregate_id, o.event_type, o.exchange_name, o.routing_key,
              o.payload, o.lease_token, o.publish_attempts, o.created_at
""")
OUTBOX_CONFIRM = text("""
    UPDATE integration.outbox
    SET published_at = clock_timestamp(), lease_token = NULL, lease_until = NULL
    WHERE id = :id AND lease_token = :token AND published_at IS NULL
      AND lease_until > clock_timestamp()
    RETURNING id
""")
OUTBOX_DEFER = text("""
    UPDATE integration.outbox
    SET available_at = clock_timestamp() + make_interval(secs => :delay),
        lease_token = NULL, lease_until = NULL
    WHERE id = :id AND lease_token = :token AND published_at IS NULL
      AND lease_until > clock_timestamp()
    RETURNING id
""")


# First durable command handoff. The outbox is authoritative even if its ACK
# has not yet been recorded. All commands must match the original JSON exactly.
CLAIM_COMMAND = text("""
    SELECT 1 FROM integration.outbox
    WHERE id = :message_id AND aggregate_id = :generation_id
      AND event_type = 'attempt.submit' AND exchange_name = 'generation.commands.v1'
      AND routing_key = :routing_key AND payload = :payload
""").bindparams(bindparam("payload", type_=JSONB))
CLAIM_LOCK_GENERATION = text("""
    SELECT status, deadline_at > clock_timestamp() AS within_deadline
    FROM generation.generations WHERE id = :generation_id FOR UPDATE
""")
CLAIM_LOCK_ATTEMPT = text("""
    SELECT a.status, a.fence, a.worker_service_id, a.external_task_id,
           r.manifest_version, d.manifest_digest
    FROM generation.generation_attempts a
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN catalog.provider_models r ON r.id = a.provider_model_id
    JOIN catalog.provider_manifests d ON d.provider_id = p.id
        AND d.manifest_version = r.manifest_version
    WHERE a.id = :attempt_id AND a.generation_id = :generation_id
      AND a.provider_id = :provider_id AND p.slug = :provider
      AND a.account_id = :account_id
    FOR UPDATE OF a
""")
CLAIM_INBOX_EXISTS = text("""
    SELECT 1 FROM integration.inbox WHERE consumer_name = :consumer AND message_id = :message_id
""")
CLAIM_AUTHORIZE = text("""
    SELECT 1 FROM generation.generation_attempts a
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN security.service_identities s ON s.id = :service_id AND s.provider_id = p.id
    JOIN providers.provider_accounts pa ON pa.id = a.account_id AND pa.provider_id = p.id
    JOIN security.provider_credentials c ON c.id = a.credential_id AND c.account_id = pa.id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN catalog.models cm ON cm.id = a.model_id
    JOIN providers.account_model_access ma ON ma.account_id = pa.id
        AND ma.provider_model_id = pm.id AND ma.provider_id = p.id
    JOIN generation.account_reservations res ON res.attempt_id = a.id AND res.account_id = pa.id
    JOIN billing.wallet_holds h ON h.generation_id = a.generation_id
    WHERE a.id = :attempt_id AND p.enabled AND s.enabled AND s.auth_version = :auth_version
      AND pa.status = 'active' AND pa.health_status = 'healthy'
      AND c.status = 'active' AND c.purpose = 'generation' AND c.auth_type = 'api_key'
      AND c.encryption_alg = 'AES-256-GCM' AND (c.expires_at IS NULL OR c.expires_at >
          clock_timestamp())
      AND pm.enabled AND cm.enabled AND ma.enabled AND res.status = 'held' AND h.status = 'held'
    FOR SHARE OF p, s, pa, c, pm, cm, ma, res, h
""")
CLAIM_BIND_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET worker_service_id = :service_id,
        worker_auth_version = :auth_version, worker_instance_id = :instance_id,
        lease_expires_at = clock_timestamp() + make_interval(secs => :lease_seconds)
    WHERE id = :attempt_id AND status = 'reserved' AND fence = :fence
      AND worker_service_id IS NULL AND external_task_id IS NULL
    RETURNING id
""")
CLAIM_INSERT_INBOX = text("""
    INSERT INTO integration.inbox (consumer_name, message_id) VALUES (:consumer, :message_id)
    ON CONFLICT (consumer_name, message_id) DO NOTHING RETURNING message_id
""")


# Intent and recovery always lock generation before attempt, like claim/dispatch.
INTENT_LOCK_GENERATION = text("""
    SELECT state_version FROM generation.generations
    WHERE id = :generation_id AND status = 'dispatched' AND deadline_at > clock_timestamp()
    FOR UPDATE
""")
INTENT_LOCK_ATTEMPT = text("""
    SELECT a.external_idempotency_key FROM generation.generation_attempts a
    JOIN catalog.provider_models r ON r.id = a.provider_model_id
    JOIN catalog.provider_manifests d ON d.provider_id = a.provider_id AND d.manifest_version
        = r.manifest_version
    JOIN providers.providers p ON p.id = a.provider_id
    WHERE a.id = :attempt_id AND a.generation_id = :generation_id
      AND a.provider_id = :provider_id AND p.slug = :provider
      AND a.worker_service_id = :service_id AND a.worker_auth_version = :auth_version
      AND a.worker_instance_id = :instance_id AND a.fence = :fence
      AND a.lease_expires_at > clock_timestamp() AND a.status = 'reserved'
      AND a.external_task_id IS NULL AND a.submitted_at IS NULL
      AND r.manifest_version = :manifest_version AND d.manifest_digest = :manifest_digest
    FOR UPDATE OF a
""")
INTENT_UPDATE_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET status = 'submitting',
        lease_expires_at = clock_timestamp() + make_interval(secs => :lease_seconds)
    WHERE id = :attempt_id AND status = 'reserved' AND fence = :fence
      AND lease_expires_at > clock_timestamp() AND submitted_at IS NULL
    RETURNING id
""")
INTENT_UPDATE_GENERATION = text("""
    UPDATE generation.generations SET status = 'submitting', state_version = state_version + 1,
        updated_at = clock_timestamp()
    WHERE id = :generation_id AND status = 'dispatched' AND deadline_at > clock_timestamp()
      AND state_version = :state_version RETURNING state_version
""")
INTENT_EVENT = text("""
    INSERT INTO generation.generation_events (id, generation_id, attempt_id, event_type,
        state_version, payload)
    VALUES (:id, :generation_id, :attempt_id, :event_type, :state_version, :payload)
""").bindparams(bindparam("payload", type_=JSONB))

# An expired submit may have reached the upstream. Never release either reserve
# or resubmit it based on the lease alone. Keep both records in a live state.
INTENT_EXPIRED_GENERATIONS = text("""
    SELECT g.id, g.state_version FROM generation.generations g
    WHERE g.status = 'submitting' AND EXISTS (
        SELECT 1 FROM generation.generation_attempts a WHERE a.generation_id = g.id
          AND a.status = 'submitting' AND a.external_task_id IS NULL
          AND a.lease_expires_at <= clock_timestamp())
    ORDER BY g.updated_at, g.id LIMIT :limit FOR UPDATE OF g SKIP LOCKED
""")
INTENT_EXPIRED_ATTEMPT = text("""
    SELECT id FROM generation.generation_attempts WHERE generation_id = :generation_id
      AND status = 'submitting' AND external_task_id IS NULL
      AND lease_expires_at <= clock_timestamp() FOR UPDATE SKIP LOCKED
""")
INTENT_QUARANTINE_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET status = 'unknown', error_code =
        'SUBMIT_OUTCOME_UNKNOWN'
    WHERE id = :attempt_id AND status = 'submitting' AND external_task_id IS NULL
      AND lease_expires_at <= clock_timestamp() RETURNING id
""")
INTENT_QUARANTINE_GENERATION = text("""
    UPDATE generation.generations SET status = 'needs_reconciliation',
        error_code = 'SUBMIT_OUTCOME_UNKNOWN', state_version = state_version + 1,
        updated_at = clock_timestamp()
    WHERE id = :generation_id AND status = 'submitting' AND state_version = :state_version
    RETURNING state_version
""")


# A receipt records an upstream task, not success or a financial settlement.
# Lock in the same order as intent/recovery. A repeated receipt is read-only.
RECEIPT_LOCK_GENERATION = text("""
    SELECT status, state_version FROM generation.generations
    WHERE id = :generation_id AND status IN ('submitting', 'processing')
    FOR UPDATE
""")
RECEIPT_LOCK_ATTEMPT = text("""
    SELECT a.status, a.external_task_id FROM generation.generation_attempts a
    JOIN security.service_identities s ON s.id = a.worker_service_id AND s.provider_id =
        a.provider_id
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN catalog.provider_models r ON r.id = a.provider_model_id
    JOIN catalog.provider_manifests d ON d.provider_id = a.provider_id AND d.manifest_version
        = r.manifest_version
    WHERE a.id = :attempt_id AND a.generation_id = :generation_id
      AND a.provider_id = :provider_id AND p.slug = :provider
      AND a.worker_service_id = :service_id AND a.worker_auth_version = :auth_version
      AND s.enabled AND s.auth_version = :auth_version
      AND a.worker_instance_id = :instance_id AND a.fence = :fence
      AND a.lease_expires_at > clock_timestamp()
      AND r.manifest_version = :manifest_version AND d.manifest_digest = :manifest_digest
      AND a.status IN ('submitting', 'processing')
    FOR UPDATE OF a FOR SHARE OF s
""")
RECEIPT_UPDATE_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET status = 'processing',
        external_task_id = :external_task_id, submitted_at = clock_timestamp(),
        next_poll_at = clock_timestamp() + make_interval(secs => :poll_seconds)
    WHERE id = :attempt_id AND status = 'submitting' AND fence = :fence
      AND external_task_id IS NULL AND submitted_at IS NULL
      AND lease_expires_at > clock_timestamp()
    RETURNING id
""")
RECEIPT_UPDATE_GENERATION = text("""
    UPDATE generation.generations SET status = 'processing', state_version = state_version + 1,
        updated_at = clock_timestamp()
    WHERE id = :generation_id AND status = 'submitting' AND state_version = :state_version
    RETURNING state_version
""")


# Polling is an upstream read, not submission. Reclaim only known task IDs.
# Generation-before-attempt locking is shared with the submit path.
POLL_LOCK_GENERATION = text("""
    SELECT g.id FROM generation.generations g
    JOIN generation.generation_attempts a ON a.generation_id = g.id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN catalog.provider_manifests m ON m.provider_id = a.provider_id
        AND m.manifest_version = pm.manifest_version
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN providers.provider_accounts pa ON pa.id = a.account_id
    JOIN security.provider_credentials c ON c.id = a.credential_id
    JOIN generation.account_reservations res ON res.attempt_id = a.id
    JOIN billing.wallet_holds h ON h.generation_id = g.id
    WHERE g.status = 'processing' AND a.status = 'processing'
      AND a.provider_id = :provider_id AND p.slug = :provider AND p.enabled
      AND pm.manifest_version = :manifest_version AND m.manifest_digest = :manifest_digest
      AND pa.status IN ('active', 'draining') AND c.status IN ('active', 'retiring')
      AND c.purpose = 'generation' AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND res.status = 'held' AND h.status = 'held'
      AND a.external_task_id IS NOT NULL AND a.next_poll_at <= clock_timestamp()
      AND a.fence < 9223372036854775807
      AND (a.lease_expires_at IS NULL OR a.lease_expires_at <= clock_timestamp())
    ORDER BY a.next_poll_at, a.id LIMIT 1 FOR UPDATE OF g SKIP LOCKED
""")
POLL_LOCK_ATTEMPT = text("""
    SELECT a.id FROM generation.generation_attempts a
    JOIN security.service_identities s ON s.id = :service_id AND s.provider_id = a.provider_id
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN providers.provider_accounts pa ON pa.id = a.account_id
    JOIN security.provider_credentials c ON c.id = a.credential_id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN catalog.provider_manifests m ON m.provider_id = a.provider_id
        AND m.manifest_version = pm.manifest_version
    JOIN generation.account_reservations res ON res.attempt_id = a.id
    JOIN billing.wallet_holds h ON h.generation_id = a.generation_id
    WHERE a.generation_id = :generation_id AND a.status = 'processing'
      AND a.provider_id = :provider_id AND p.slug = :provider AND p.enabled
      AND s.enabled AND s.auth_version = :auth_version
      AND pm.manifest_version = :manifest_version AND m.manifest_digest = :manifest_digest
      AND pa.status IN ('active', 'draining') AND c.status IN ('active', 'retiring')
      AND c.purpose = 'generation' AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND res.status = 'held' AND h.status = 'held'
      AND a.external_task_id IS NOT NULL AND a.next_poll_at <= clock_timestamp()
      AND a.fence < 9223372036854775807
      AND (a.lease_expires_at IS NULL OR a.lease_expires_at <= clock_timestamp())
    FOR UPDATE OF a FOR SHARE OF s, p, pa, c, pm, res, h
""")
POLL_BIND_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET worker_service_id = :service_id,
        worker_auth_version = :auth_version, worker_instance_id = :instance_id,
        fence = fence + 1, poll_claimed_at = clock_timestamp(),
        lease_expires_at = clock_timestamp() + make_interval(secs => :lease_seconds)
    WHERE id = :attempt_id AND status = 'processing' AND external_task_id IS NOT NULL
      AND next_poll_at <= clock_timestamp() AND fence < 9223372036854775807
      AND (lease_expires_at IS NULL OR lease_expires_at <= clock_timestamp())
    RETURNING id AS attempt_id, generation_id, account_id, fence, external_task_id
""")
POLL_REPORT_LOCK_GENERATION = text("""
    SELECT status, state_version FROM generation.generations
    WHERE id = :generation_id FOR UPDATE
""")
POLL_REPORT_LOCK_ATTEMPT = text("""
    SELECT a.status FROM generation.generation_attempts a
    JOIN security.service_identities s ON s.id = a.worker_service_id AND s.provider_id =
        a.provider_id
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN catalog.provider_manifests m ON m.provider_id = a.provider_id
        AND m.manifest_version = pm.manifest_version
    WHERE a.id = :attempt_id AND a.generation_id = :generation_id
      AND a.provider_id = :provider_id AND p.slug = :provider
      AND a.worker_service_id = :service_id AND a.worker_auth_version = :auth_version
      AND s.enabled AND s.auth_version = :auth_version
      AND a.worker_instance_id = :instance_id AND a.fence = :fence
      AND a.external_task_id IS NOT NULL
      AND pm.manifest_version = :manifest_version AND m.manifest_digest = :manifest_digest
    FOR UPDATE OF a FOR SHARE OF s
""")
POLL_FIND_OBSERVATION = text("""
    SELECT state, result_count FROM generation.poll_observations
    WHERE attempt_id = :attempt_id AND fence = :fence
""")
POLL_FINISH_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET status = :attempt_status,
        error_code = :error_code, poll_claimed_at = NULL,
        lease_expires_at = clock_timestamp(),
        next_poll_at = CASE WHEN :attempt_status = 'processing'
            THEN clock_timestamp() + make_interval(secs => :poll_seconds) ELSE NULL END
    WHERE id = :attempt_id AND status = 'processing' AND fence = :fence
      AND poll_claimed_at IS NOT NULL AND lease_expires_at > clock_timestamp()
    RETURNING id
""")
POLL_INSERT_OBSERVATION = text("""
    INSERT INTO generation.poll_observations (attempt_id, fence, state, result_count)
    VALUES (:attempt_id, :fence, :state, :result_count)
""")
POLL_FINISH_GENERATION = text("""
    UPDATE generation.generations SET status = :generation_status, error_code = :error_code,
        state_version = state_version + 1, updated_at = clock_timestamp()
    WHERE id = :generation_id AND status = 'processing' AND state_version = :state_version
    RETURNING state_version
""")


# A reserved attempt has never received submit permission. Reissue its command
# with a new fence/message ID, retaining the original account and wallet holds.
RESERVED_RECOVERY_GENERATIONS = text("""
    SELECT g.id, g.state_version FROM generation.generations g
    JOIN generation.generation_attempts a ON a.generation_id = g.id
    WHERE g.status = 'dispatched' AND g.deadline_at > clock_timestamp()
      AND a.status = 'reserved' AND a.worker_service_id IS NOT NULL
      AND a.lease_expires_at <= clock_timestamp() AND a.external_task_id IS NULL
      AND a.submitted_at IS NULL AND a.fence < 9223372036854775807
    ORDER BY a.lease_expires_at, g.id LIMIT :limit FOR UPDATE OF g SKIP LOCKED
""")
RESERVED_RECOVERY_ATTEMPT = text("""
    SELECT a.id, a.account_id, a.fence, p.slug AS provider, a.operation,
           pm.external_model_id, g.request_payload
    FROM generation.generation_attempts a
    JOIN generation.generations g ON g.id = a.generation_id
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN generation.account_reservations r ON r.attempt_id = a.id AND r.account_id = a.account_id
    JOIN billing.wallet_holds h ON h.generation_id = g.id
    WHERE a.generation_id = :generation_id AND g.status = 'dispatched'
      AND g.deadline_at > clock_timestamp() AND a.status = 'reserved'
      AND a.worker_service_id IS NOT NULL AND a.lease_expires_at <= clock_timestamp()
      AND a.external_task_id IS NULL AND a.submitted_at IS NULL
      AND a.fence < 9223372036854775807 AND r.status = 'held' AND h.status = 'held'
    FOR UPDATE OF a FOR SHARE OF r, h
""")
RESERVED_RECOVERY_RESET = text("""
    UPDATE generation.generation_attempts SET fence = fence + 1,
        worker_service_id = NULL, worker_auth_version = NULL,
        worker_instance_id = NULL, lease_expires_at = NULL
    WHERE id = :attempt_id AND generation_id = :generation_id AND status = 'reserved'
      AND worker_service_id IS NOT NULL AND lease_expires_at <= clock_timestamp()
      AND external_task_id IS NULL AND submitted_at IS NULL AND fence = :fence
      AND fence < 9223372036854775807
    RETURNING fence
""")
RESERVED_RECOVERY_VERSION = text("""
    UPDATE generation.generations SET state_version = state_version + 1,
        updated_at = clock_timestamp()
    WHERE id = :generation_id AND status = 'dispatched' AND state_version = :state_version
      AND deadline_at > clock_timestamp()
    RETURNING state_version
""")


MEDIA_LOCK_GENERATION = text("""
    SELECT g.id FROM generation.generations g
    JOIN generation.generation_attempts a ON a.generation_id = g.id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN catalog.provider_manifests m ON m.provider_id = a.provider_id
        AND m.manifest_version = pm.manifest_version
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN providers.provider_accounts pa ON pa.id = a.account_id
    JOIN security.provider_credentials c ON c.id = a.credential_id
    JOIN generation.account_reservations res ON res.attempt_id = a.id
    JOIN billing.wallet_holds h ON h.generation_id = g.id
    WHERE g.status = 'uploading' AND a.status = 'uploading'
      AND a.provider_id = :provider_id AND p.slug = :provider AND p.enabled
      AND pm.manifest_version = :manifest_version AND m.manifest_digest = :manifest_digest
      AND pa.status IN ('active', 'draining') AND c.status IN ('active', 'retiring')
      AND c.purpose = 'generation' AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND res.status = 'held' AND h.status = 'held'
      AND a.external_task_id IS NOT NULL AND EXISTS (SELECT 1 FROM generation.poll_observations obs
          WHERE obs.attempt_id = a.id AND obs.state = 'succeeded')
      AND NOT EXISTS (SELECT 1 FROM generation.media_receipts mr WHERE mr.attempt_id = a.id
          AND mr.fence = a.fence)
      AND a.fence < 9223372036854775807
      AND (a.lease_expires_at IS NULL OR a.lease_expires_at <= clock_timestamp())
    ORDER BY a.lease_expires_at NULLS FIRST, a.id LIMIT 1 FOR UPDATE OF g SKIP LOCKED
""")
MEDIA_LOCK_ATTEMPT = text("""
    SELECT a.id FROM generation.generation_attempts a
    JOIN security.service_identities s ON s.id = :service_id AND s.provider_id = a.provider_id
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN providers.provider_accounts pa ON pa.id = a.account_id
    JOIN security.provider_credentials c ON c.id = a.credential_id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN catalog.provider_manifests m ON m.provider_id = a.provider_id
        AND m.manifest_version = pm.manifest_version
    JOIN generation.account_reservations res ON res.attempt_id = a.id
    JOIN billing.wallet_holds h ON h.generation_id = a.generation_id
    WHERE a.generation_id = :generation_id AND a.status = 'uploading'
      AND a.provider_id = :provider_id AND p.slug = :provider AND p.enabled
      AND s.enabled AND s.auth_version = :auth_version
      AND pm.manifest_version = :manifest_version AND m.manifest_digest = :manifest_digest
      AND pa.status IN ('active', 'draining') AND c.status IN ('active', 'retiring')
      AND c.purpose = 'generation' AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND res.status = 'held' AND h.status = 'held'
      AND a.external_task_id IS NOT NULL AND EXISTS (SELECT 1 FROM generation.poll_observations obs
          WHERE obs.attempt_id = a.id AND obs.state = 'succeeded')
      AND NOT EXISTS (SELECT 1 FROM generation.media_receipts mr WHERE mr.attempt_id = a.id
          AND mr.fence = a.fence)
      AND a.fence < 9223372036854775807
      AND (a.lease_expires_at IS NULL OR a.lease_expires_at <= clock_timestamp())
    FOR UPDATE OF a FOR SHARE OF s, p, pa, c, pm, res, h
""")
MEDIA_BIND_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET worker_service_id = :service_id,
        worker_auth_version = :auth_version, worker_instance_id = :instance_id,
        fence = fence + 1, media_claimed_at = clock_timestamp(), poll_claimed_at = NULL,
        lease_expires_at = clock_timestamp() + make_interval(secs => :lease_seconds)
    WHERE id = :attempt_id AND status = 'uploading' AND external_task_id IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM generation.media_receipts mr WHERE mr.attempt_id =
          generation_attempts.id AND mr.fence = generation_attempts.fence)
      AND EXISTS (SELECT 1 FROM generation.poll_observations obs
          WHERE obs.attempt_id = generation_attempts.id AND obs.state = 'succeeded') AND
              fence < 9223372036854775807
      AND (lease_expires_at IS NULL OR lease_expires_at <= clock_timestamp())
    RETURNING id AS attempt_id, generation_id, account_id, fence, external_task_id,
        (SELECT obs.result_count FROM generation.poll_observations obs
         WHERE obs.attempt_id = generation_attempts.id AND obs.state = 'succeeded'
         ORDER BY obs.fence DESC LIMIT 1) AS result_count
""")


MEDIA_STAGE_LOCK_GENERATION = text("""
    SELECT id FROM generation.generations WHERE id = :generation_id
        AND status = 'uploading' FOR UPDATE
""")
MEDIA_STAGE_BINDING = text("""
    SELECT g.user_id, g.operation, (SELECT obs.result_count FROM generation.poll_observations obs
        WHERE obs.attempt_id = a.id AND obs.state = 'succeeded' ORDER BY obs.fence DESC LIMIT
            1) AS result_count
    FROM generation.generation_attempts a
    JOIN generation.generations g ON g.id = a.generation_id
    JOIN security.service_identities s ON s.id = a.worker_service_id AND s.provider_id =
        a.provider_id
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN catalog.provider_models pm ON pm.id = a.provider_model_id
    JOIN catalog.provider_manifests m ON m.provider_id = a.provider_id AND m.manifest_version
        = pm.manifest_version
    JOIN providers.provider_accounts pa ON pa.id = a.account_id
    JOIN security.provider_credentials c ON c.id = a.credential_id
    JOIN generation.account_reservations r ON r.attempt_id = a.id AND r.account_id = a.account_id
    JOIN billing.wallet_holds h ON h.generation_id = g.id
    WHERE g.id = :generation_id AND a.id = :attempt_id AND g.status = 'uploading' AND
        a.status = 'uploading'
      AND a.provider_id = :provider_id AND p.slug = :provider AND p.enabled
      AND a.worker_service_id = :service_id AND a.worker_auth_version = :auth_version
      AND s.enabled AND s.auth_version = :auth_version AND a.worker_instance_id = :instance_id
      AND a.fence = :fence AND a.media_claimed_at IS NOT NULL AND a.external_task_id IS NOT NULL
      AND a.lease_expires_at > clock_timestamp()
      AND pm.manifest_version = :manifest_version AND m.manifest_digest = :manifest_digest
      AND pa.status IN ('active', 'draining') AND c.status IN ('active', 'retiring')
      AND c.purpose = 'generation' AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND r.status = 'held' AND h.status = 'held'
    FOR UPDATE OF a FOR SHARE OF s, p, pm, pa, c, r, h
""")
MEDIA_STAGE_RECEIPTS = text("""
    SELECT output_index, object_key, content_type, byte_size, sha256 FROM generation.media_receipts
    WHERE attempt_id = :attempt_id AND fence = :fence ORDER BY output_index
""")
MEDIA_STAGE_INSERT = text("""
    INSERT INTO generation.media_receipts (attempt_id, generation_id, user_id, fence,
        output_index, object_key, content_type, byte_size, sha256)
    VALUES (:attempt_id, :generation_id, :user_id, :fence,
        :output_index, :object_key, :content_type, :byte_size, :sha256)
""")


# A complete immutable receipt batch is durable evidence; no live worker is required.
SETTLEMENT_DUE = text("""
    SELECT g.id AS generation_id, g.user_id, g.status FROM generation.generations g
    JOIN generation.generation_attempts a ON a.generation_id = g.id
    WHERE (g.status = 'uploading' AND a.status = 'uploading'
      AND EXISTS (SELECT 1 FROM generation.media_receipts mr
          WHERE mr.attempt_id = a.id AND mr.fence = a.fence))
      OR (g.status = 'needs_reconciliation' AND a.status = 'unknown'
          AND a.external_task_id IS NOT NULL AND a.submitted_at IS NOT NULL
          AND EXISTS (SELECT 1 FROM generation.poll_observations obs
              WHERE obs.attempt_id = a.id AND obs.fence = a.fence
                AND obs.state IN ('failed', 'cancelled') AND obs.result_count = 0))
    ORDER BY g.updated_at, g.id LIMIT :limit
""")
SETTLEMENT_LOCK_GENERATION = text("""
    SELECT status, operation, error_code FROM generation.generations
    WHERE id = :generation_id AND user_id = :user_id FOR UPDATE
""")
SETTLEMENT_LOCK_ATTEMPT = text("""
    SELECT a.id AS attempt_id, a.fence, a.account_id, a.estimated_cost, a.cost_unit,
        (SELECT obs.result_count FROM generation.poll_observations obs
         WHERE obs.attempt_id = a.id AND obs.state = 'succeeded'
         ORDER BY obs.fence DESC LIMIT 1) AS result_count
    FROM generation.generation_attempts a
    WHERE a.generation_id = :generation_id AND a.status = 'uploading'
      AND a.external_task_id IS NOT NULL AND a.media_claimed_at IS NOT NULL
    FOR UPDATE OF a
""")
SETTLEMENT_RECEIPTS = text("""
    SELECT output_index, object_key, content_type, byte_size, sha256
    FROM generation.media_receipts WHERE generation_id = :generation_id
      AND user_id = :user_id AND attempt_id = :attempt_id AND fence = :fence
    ORDER BY output_index
""")
SETTLEMENT_LOCK_ACCOUNT = text("""
    SELECT id FROM providers.provider_accounts WHERE id = :account_id FOR UPDATE
""")
SETTLEMENT_RELEASE_RESERVATION = text("""
    UPDATE generation.account_reservations SET status = 'released', released_at = clock_timestamp()
    WHERE attempt_id = :attempt_id AND account_id = :account_id AND status = 'held'
      AND estimated_cost = :estimated_cost AND cost_unit = :cost_unit RETURNING id
""")
SETTLEMENT_RELEASE_ACCOUNT = text("""
    UPDATE providers.provider_accounts SET active_tasks = active_tasks - 1,
        reserved_balance = reserved_balance - :estimated_cost,
        balance_checked_at = NULL, updated_at = clock_timestamp()
    WHERE id = :account_id AND active_tasks > 0 AND balance_unit = :cost_unit
      AND reserved_balance <> 'NaN'::numeric AND reserved_balance >= :estimated_cost
    RETURNING id
""")
SETTLEMENT_INSERT_ASSET = text("""
    INSERT INTO generation.assets (id, user_id, generation_id, attempt_id, output_index,
        kind, object_key, content_type, byte_size, sha256, storage_state)
    VALUES (:id, :user_id, :generation_id, :attempt_id, :output_index,
        :kind, :object_key, :content_type, :byte_size, :sha256, 'ready')
""")
SETTLEMENT_FINISH_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET status = 'succeeded', finished_at = clock_timestamp(),
        lease_expires_at = NULL, next_poll_at = NULL,
        worker_instance_id = NULL, worker_service_id = NULL, worker_auth_version = NULL,
        poll_claimed_at = NULL, media_claimed_at = NULL
    WHERE id = :attempt_id AND generation_id = :generation_id AND fence = :fence
      AND status = 'uploading' RETURNING id
""")
SETTLEMENT_FINISH_GENERATION = text("""
    UPDATE generation.generations SET status = 'completed', finished_at = clock_timestamp(),
        updated_at = clock_timestamp(), state_version = state_version + 1
    WHERE id = :generation_id AND user_id = :user_id AND status = 'uploading'
    RETURNING state_version
""")

SETTLEMENT_LOCK_FAILED_ATTEMPT = text("""
    SELECT a.id AS attempt_id, a.fence, a.account_id, a.estimated_cost, a.cost_unit,
        a.error_code, obs.state AS observed_state, obs.result_count,
        EXISTS (SELECT 1 FROM generation.poll_observations previous
            JOIN generation.generation_attempts prior ON prior.id = previous.attempt_id
            WHERE prior.generation_id = a.generation_id AND previous.state = 'succeeded') AS
                has_success,
        EXISTS (SELECT 1 FROM generation.media_receipts mr
            WHERE mr.generation_id = a.generation_id) AS has_receipts
    FROM generation.generation_attempts a
    JOIN generation.poll_observations obs ON obs.attempt_id = a.id AND obs.fence = a.fence
    WHERE a.generation_id = :generation_id AND a.status = 'unknown'
      AND a.external_task_id IS NOT NULL AND a.submitted_at IS NOT NULL
      AND obs.state IN ('failed', 'cancelled') AND obs.result_count = 0
    FOR UPDATE OF a
""")
SETTLEMENT_FAIL_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET status = :terminal_status,
        finished_at = clock_timestamp(), lease_expires_at = NULL, next_poll_at = NULL,
        worker_instance_id = NULL, worker_service_id = NULL, worker_auth_version = NULL,
        poll_claimed_at = NULL, media_claimed_at = NULL
    WHERE id = :attempt_id AND generation_id = :generation_id AND fence = :fence
      AND status = 'unknown' AND error_code = :error_code RETURNING id
""")
SETTLEMENT_FAIL_GENERATION = text("""
    UPDATE generation.generations SET status = :terminal_status, finished_at = clock_timestamp(),
        updated_at = clock_timestamp(), state_version = state_version + 1
    WHERE id = :generation_id AND user_id = :user_id AND status = 'needs_reconciliation'
      AND error_code = :error_code RETURNING state_version
""")

# Read side: a completed generation and a succeeded attempt must agree on ownership.
# A single statement distinguishes an owned empty generation from a foreign one.
ASSETS_BY_GENERATION = text("""
    SELECT g.id AS generation_id, g.user_id, outputs.*
    FROM generation.generations g
    LEFT JOIN LATERAL (
        SELECT a.id, a.attempt_id, a.output_index, a.kind, a.object_key,
            a.content_type, a.byte_size, a.sha256, a.created_at
        FROM generation.assets a
        JOIN generation.generation_attempts t
            ON t.id = a.attempt_id AND t.generation_id = a.generation_id
        WHERE a.user_id = g.user_id AND a.generation_id = g.id
            AND g.status = 'completed' AND t.status = 'succeeded'
            AND a.storage_state = 'ready' AND a.deleted_at IS NULL
            AND a.kind IN ('image', 'video') AND a.output_index IS NOT NULL
        ORDER BY a.output_index, a.id
        LIMIT :limit
    ) outputs ON true
    WHERE g.id = :generation_id AND g.user_id = :user_id
    ORDER BY outputs.output_index, outputs.id
""")
ASSET_BY_ID = text("""
    SELECT a.id, a.user_id, a.generation_id, a.attempt_id, a.output_index,
        a.kind, a.object_key, a.content_type, a.byte_size, a.sha256, a.created_at
    FROM generation.assets a
    JOIN generation.generations g ON g.id = a.generation_id AND g.user_id = a.user_id
    JOIN generation.generation_attempts t
        ON t.id = a.attempt_id AND t.generation_id = a.generation_id
    WHERE a.id = :asset_id AND a.user_id = :user_id
        AND g.status = 'completed' AND t.status = 'succeeded'
        AND a.storage_state = 'ready' AND a.deleted_at IS NULL
        AND a.kind IN ('image', 'video') AND a.output_index IS NOT NULL
""")


# Mock-only account health probe. Do not refresh balances while jobs are held.
MOCK_HEALTH_CANDIDATES = text("""
    SELECT a.id AS account_id, a.updated_at, c.id, c.purpose, c.auth_type,
           c.version, c.ciphertext, c.nonce, c.wrapped_dek, c.kek_id
    FROM providers.provider_accounts a
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN security.provider_credentials c ON c.account_id = a.id
    WHERE p.slug = 'mock' AND p.enabled
      AND a.status IN ('pending', 'active') AND a.active_tasks = 0
      AND a.reserved_balance = 0
      AND (a.cooldown_until IS NULL OR a.cooldown_until <= clock_timestamp())
      AND c.status = 'active' AND c.purpose = 'generation'
      AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND (a.last_health_at IS NULL OR a.last_health_at <
           clock_timestamp() - interval '30 seconds')
    ORDER BY a.last_health_at NULLS FIRST, a.id
    LIMIT :limit
""")

MOCK_HEALTH_RECORD = text("""
    WITH observed AS (
    UPDATE providers.provider_accounts a
    SET status = CASE WHEN :available THEN 'active' ELSE a.status END,
        health_status = CASE WHEN :available THEN 'healthy' ELSE 'unknown' END,
        last_health_at = clock_timestamp(),
        balance = CASE WHEN :available THEN :balance ELSE a.balance END,
        balance_unit = CASE WHEN :available THEN :unit ELSE a.balance_unit END,
        balance_checked_at = CASE WHEN :available THEN clock_timestamp() ELSE NULL END,
        cooldown_until = CASE WHEN :cooldown > 0 THEN
            GREATEST(a.cooldown_until, clock_timestamp() + make_interval(secs => :cooldown))
            ELSE a.cooldown_until END,
        updated_at = clock_timestamp()
    WHERE a.id = :account_id AND a.updated_at = :updated_at
      AND a.status IN ('pending', 'active') AND a.active_tasks = 0
      AND a.reserved_balance = 0
      AND EXISTS (SELECT 1 FROM providers.providers p
                  WHERE p.id = a.provider_id AND p.slug = 'mock' AND p.enabled)
      AND EXISTS (SELECT 1 FROM security.provider_credentials c
                  WHERE c.id = :credential_id AND c.account_id = a.id
                    AND c.status = 'active' AND c.purpose = 'generation'
                    AND c.auth_type = 'api_key'
                    AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp()))
    RETURNING a.id, a.provider_id, a.last_health_at, a.balance, a.balance_unit, a.cooldown_until
    )
    INSERT INTO integration.outbox
        (id, event_type, aggregate_id, exchange_name, routing_key, payload, created_at)
    SELECT :event_id, 'provider.health.observed', id, 'generation.events.v1',
        'provider.health.observed',
        jsonb_strip_nulls(jsonb_build_object(
            'schema_version', 1, 'event_id', CAST(:event_id AS uuid), 'provider_id', provider_id,
            'account_id', id, 'available', CAST(:available AS boolean),
            'balance', CASE WHEN :available THEN balance::text ELSE NULL END,
            'unit', CASE WHEN :available THEN balance_unit ELSE NULL END,
            'cooldown_until', cooldown_until)),
        last_health_at
    FROM observed RETURNING aggregate_id
""")


AUTHORIZE_PROVIDER_SESSION = text("""
    SELECT c.auth_type
    FROM security.provider_credentials c
    JOIN providers.provider_accounts a ON a.id = c.account_id
    JOIN providers.providers p ON p.id = a.provider_id
    WHERE a.id = :account_id AND p.id = :provider_id AND p.enabled
      AND a.status IN ('pending', 'active')
      AND c.version = :credential_version AND c.purpose = 'generation'
      AND NOT EXISTS (SELECT 1 FROM security.provider_session_revocations r
          WHERE r.provider_id = p.id AND r.account_id = a.id
            AND r.credential_version = c.version)
      AND c.status = 'active' AND c.auth_type IN ('password', 'client_credentials')
      AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
""")


# Permanent denial for token sessions, independent of Redis availability.
ENQUEUE_SESSION_REVOCATIONS = text("""
    INSERT INTO security.provider_session_revocations
        (provider_id, account_id, credential_version)
    SELECT :provider_id, c.account_id, c.version
    FROM security.provider_credentials c
    WHERE c.account_id = :account_id AND c.purpose = 'generation'
      AND c.auth_type IN ('password', 'client_credentials')
      AND c.version <= :through_version
    ON CONFLICT (provider_id, account_id, credential_version) DO NOTHING
""")

SESSION_REVOCATION_CLAIM = text("""
    WITH due AS (
        SELECT provider_id, account_id, credential_version
        FROM security.provider_session_revocations
        WHERE processed_at IS NULL AND next_attempt_at <= clock_timestamp()
          AND (lease_until IS NULL OR lease_until <= clock_timestamp())
        ORDER BY next_attempt_at, created_at, provider_id, account_id, credential_version
        LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    UPDATE security.provider_session_revocations r
    SET lease_token = :token, lease_until = clock_timestamp() + interval '30 seconds',
        attempts = LEAST(r.attempts::bigint + 1, 2147483647)::integer
    FROM due
    WHERE (r.provider_id, r.account_id, r.credential_version) =
          (due.provider_id, due.account_id, due.credential_version)
    RETURNING r.provider_id, r.account_id, r.credential_version, r.lease_token, r.attempts
""")

SESSION_REVOCATION_CONFIRM = text("""
    UPDATE security.provider_session_revocations
    SET processed_at = clock_timestamp(), lease_token = NULL, lease_until = NULL
    WHERE provider_id = :provider_id AND account_id = :account_id
      AND credential_version = :credential_version AND lease_token = :token
      AND lease_until > clock_timestamp() AND processed_at IS NULL
    RETURNING account_id
""")

SESSION_REVOCATION_DEFER = text("""
    UPDATE security.provider_session_revocations
    SET next_attempt_at = clock_timestamp() + make_interval(secs => :delay),
        lease_token = NULL, lease_until = NULL
    WHERE provider_id = :provider_id AND account_id = :account_id
      AND credential_version = :credential_version AND lease_token = :token
      AND lease_until > clock_timestamp() AND processed_at IS NULL
    RETURNING account_id
""")


UPSERT_PROVIDER_DISPATCH_LIMIT = text("""
    INSERT INTO providers.dispatch_limits (provider_id, max_active_tasks)
    VALUES (:provider_id, :max_active_tasks)
    ON CONFLICT (provider_id) DO UPDATE SET max_active_tasks = EXCLUDED.max_active_tasks
""")
LOCK_CATALOG_ROUTE = text("""
    SELECT id FROM catalog.provider_models WHERE id = :id FOR UPDATE
""")
UPSERT_ROUTE_DISPATCH_COST = text("""
    INSERT INTO catalog.route_dispatch_costs (route_id, estimated_cost, cost_unit)
    VALUES (:route_id, :estimated_cost, :cost_unit)
    ON CONFLICT (route_id) DO UPDATE SET
        estimated_cost = EXCLUDED.estimated_cost, cost_unit = EXCLUDED.cost_unit
""")


# Operator replay never claims or modifies outbox rows.
ANALYTICS_REPLAY_READ_ONLY = text("SET TRANSACTION READ ONLY")
ANALYTICS_REPLAY_PAGE = text("""
    SELECT id, aggregate_id, event_type, exchange_name, routing_key, payload, created_at
    FROM integration.published_analytics_events
    WHERE created_at >= :start_at AND created_at < :end_at
      AND (CAST(:after_at AS timestamptz) IS NULL
           OR (created_at, id) > (CAST(:after_at AS timestamptz), CAST(:after_id AS uuid)))
    ORDER BY created_at, id
    LIMIT :limit
""")


# Write the sanitized financial fact in the same transaction as the ledger entry.
LEDGER_ANALYTICS_OUTBOX = text("""
    INSERT INTO integration.outbox
        (id, event_type, aggregate_id, exchange_name, routing_key, payload, created_at)
    SELECT l.id, 'billing.ledger.recorded', l.wallet_id, 'generation.events.v1',
        'billing.ledger.recorded',
        jsonb_strip_nulls(jsonb_build_object(
            'event_id', l.id, 'schema_version', 1, 'wallet_id', l.wallet_id,
            'user_ref', l.user_id, 'generation_id', l.generation_id,
            'entry_type', l.entry_type, 'unit', w.unit,
            'delta_available', l.delta_available, 'delta_reserved', l.delta_reserved,
            'available_after', l.available_after, 'reserved_after', l.reserved_after)),
        l.created_at
    FROM billing.wallet_ledger l
    JOIN billing.user_wallets w ON w.id = l.wallet_id AND w.user_id = l.user_id
    WHERE l.id = :ledger_id
    RETURNING id
""")


# Dispatch estimates are immutable facts, never inferred actual vendor charges.
PROVIDER_ESTIMATE_OUTBOX = text("""
    WITH recorded AS (
        INSERT INTO billing.provider_cost_events
            (id, attempt_id, amount, unit, cost_kind, source, operation_key, occurred_at)
        SELECT :cost_event_id, id, estimated_cost, cost_unit, 'estimate', 'dispatch',
            'dispatch-estimate:' || id::text, created_at
        FROM generation.generation_attempts WHERE id = :attempt_id
        RETURNING id, attempt_id, amount, unit, cost_kind, occurred_at
    )
    INSERT INTO integration.outbox
        (id, event_type, aggregate_id, exchange_name, routing_key, payload, created_at)
    SELECT c.id, 'provider.cost.recorded', c.attempt_id, 'generation.events.v1',
        'provider.cost.recorded',
        jsonb_build_object(
            'schema_version', 1, 'event_id', c.id, 'provider_id', a.provider_id,
            'account_id', a.account_id, 'generation_id', a.generation_id,
            'attempt_id', a.id, 'cost_kind', c.cost_kind, 'amount', c.amount::text,
            'unit', c.unit),
        c.occurred_at
    FROM recorded c JOIN generation.generation_attempts a ON a.id = c.attempt_id
    RETURNING id
""")


# Historical ledger rows use the same immutable event identity as the live publisher.
LEGACY_LEDGER_REPLAY_PAGE = text("""
    SELECT id, aggregate_id, event_type, exchange_name, routing_key, payload, created_at
    FROM integration.legacy_ledger_analytics_events
    WHERE created_at >= :start_at AND created_at < :end_at
      AND (CAST(:after_at AS timestamptz) IS NULL
           OR (created_at, id) > (CAST(:after_at AS timestamptz), CAST(:after_id AS uuid)))
    ORDER BY created_at, id
    LIMIT :limit
""")


# Support projections are explicit allowlists. Never select request payload,
# credential data, password hashes, tokens, raw vendor responses or signed URLs.
SUPPORT_USERS = text("""
    SELECT id, email, role, status, created_at
    FROM identity.user_accounts
    WHERE (CAST(:user_id AS uuid) IS NULL OR id = :user_id)
      AND (CAST(:email AS text) IS NULL OR lower(email) = lower(:email))
      AND (CAST(:before_at AS timestamptz) IS NULL OR
           (created_at, id) < (:before_at, CAST(:before_id AS uuid)))
    ORDER BY created_at DESC, id DESC LIMIT :limit
""")
SUPPORT_GENERATIONS = text("""
    SELECT id, user_id, model_id, operation, requested_provider_id,
           quoted_price, status, created_at, deadline_at, state_version
    FROM generation.generations
    WHERE (CAST(:generation_id AS uuid) IS NULL OR id = :generation_id)
      AND (CAST(:user_id AS uuid) IS NULL OR user_id = :user_id)
      AND (CAST(:status AS text) IS NULL OR status = :status)
      AND (CAST(:before_at AS timestamptz) IS NULL OR
           (created_at, id) < (:before_at, CAST(:before_id AS uuid)))
    ORDER BY created_at DESC, id DESC LIMIT :limit
""")
SUPPORT_WALLET = text("""
    SELECT id, user_id, unit, available_balance, reserved_balance, version
    FROM billing.user_wallets WHERE user_id = :user_id AND unit = 'CREDIT'
""")
SUPPORT_LEDGER = text("""
    SELECT id, entry_type, delta_available, delta_reserved, available_after,
           reserved_after, generation_id, actor_id, created_at
    FROM billing.wallet_ledger
    WHERE wallet_id = :wallet_id AND
      (CAST(:before_at AS timestamptz) IS NULL OR
       (created_at, id) < (:before_at, CAST(:before_id AS uuid)))
    ORDER BY created_at DESC, id DESC LIMIT :limit
""")

SUPPORT_READ_ONLY = text("SET TRANSACTION READ ONLY")
SUPPORT_READ_TIMEOUT = text("SET LOCAL statement_timeout = '5s'")
SUPPORT_SNAPSHOT = text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")


PROVIDER_IMPORT_LABELS = text("""
    SELECT label FROM providers.provider_accounts
    WHERE provider_id = :provider_id AND label = ANY(CAST(:labels AS text[]))
""")


SUPPORT_PROVIDERS = text("""
    SELECT id, slug, display_name, enabled, priority, created_at
    FROM providers.providers
    WHERE (CAST(:before_at AS timestamptz) IS NULL OR
           (created_at, id) < (:before_at, CAST(:before_id AS uuid)))
    ORDER BY created_at DESC, id DESC LIMIT :limit
""")


PROVIDER_CREDENTIAL_METADATA = text("""
    SELECT id, version, auth_type, status, created_at, expires_at
    FROM security.provider_credentials
    WHERE account_id = :account_id AND purpose = 'generation'
      AND (CAST(:before AS integer) IS NULL OR version < :before)
    ORDER BY version DESC LIMIT :limit
""")
LOCK_PROVIDER_CREDENTIAL_VERSION = text("""
    SELECT version, status, auth_type FROM security.provider_credentials
    WHERE id = :credential_id AND account_id = :account_id AND purpose = 'generation'
    FOR UPDATE
""")
PROVIDER_HELD_RESERVATIONS = text("""
    SELECT EXISTS (
        SELECT 1 FROM generation.account_reservations
        WHERE account_id = :account_id AND status = 'held'
    )
""")
REVOKE_PROVIDER_CREDENTIAL = text("""
    UPDATE security.provider_credentials SET status = 'revoked'
    WHERE id = :credential_id AND account_id = :account_id
      AND purpose = 'generation' AND status <> 'revoked'
    RETURNING id
""")
ENQUEUE_EXACT_SESSION_REVOCATION = text("""
    INSERT INTO security.provider_session_revocations
        (provider_id, account_id, credential_version)
    VALUES (:provider_id, :account_id, :version)
    ON CONFLICT (provider_id, account_id, credential_version) DO NOTHING
""")
AUDIT_PROVIDER_CREDENTIAL_REVOKE = text("""
    INSERT INTO security.audit_log
        (id, actor_type, actor_id, action, resource_type, resource_id, metadata)
    VALUES (:id, 'user', :actor, 'provider_credential.revoke', 'provider_credential',
        :credential, :metadata)
""").bindparams(bindparam("metadata", type_=JSONB))


# Admin recovery of known task only. The operator supplies evidence reference,
# not a new external task ID, terminal state, or monetary amount.
RECONCILE_LOCK_GENERATION = text("""
    SELECT g.id AS generation_id, g.state_version
    FROM generation.generations g
    JOIN generation.generation_attempts a ON a.generation_id = g.id
    WHERE a.id = :attempt_id AND g.status = 'needs_reconciliation'
      AND g.error_code = 'UPSTREAM_STATUS_UNKNOWN' AND g.state_version = :state_version
    FOR UPDATE OF g
""")
RECONCILE_LOCK_KNOWN_ATTEMPT = text("""
    SELECT a.id FROM generation.generation_attempts a
    JOIN providers.providers p ON p.id = a.provider_id
    JOIN providers.provider_accounts pa ON pa.id = a.account_id
    JOIN security.provider_credentials c ON c.id = a.credential_id AND c.account_id = a.account_id
    JOIN generation.account_reservations res ON res.attempt_id = a.id
    JOIN billing.wallet_holds h ON h.generation_id = a.generation_id
    WHERE a.id = :attempt_id AND a.generation_id = :generation_id
      AND a.status = 'unknown' AND a.error_code = 'UPSTREAM_STATUS_UNKNOWN'
      AND a.fence = :fence AND a.external_task_id IS NOT NULL AND a.submitted_at IS NOT NULL
      AND (a.lease_expires_at IS NULL OR a.lease_expires_at <= clock_timestamp())
      AND p.enabled AND pa.status IN ('active','draining') AND c.status IN ('active','retiring')
      AND c.purpose = 'generation' AND c.auth_type = 'api_key' AND c.encryption_alg = 'AES-256-GCM'
      AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp())
      AND res.status = 'held' AND h.status = 'held'
      AND EXISTS (SELECT 1 FROM generation.poll_observations obs
          WHERE obs.attempt_id = a.id AND obs.fence = a.fence AND obs.state = 'unknown')
      AND NOT EXISTS (SELECT 1 FROM generation.poll_observations obs
          JOIN generation.generation_attempts prior ON prior.id = obs.attempt_id
          WHERE prior.generation_id = a.generation_id
            AND obs.state IN ('succeeded','failed','cancelled'))
      AND NOT EXISTS (SELECT 1 FROM generation.media_receipts mr
          WHERE mr.generation_id = a.generation_id)
      AND NOT EXISTS (SELECT 1 FROM generation.generation_attempts other
          WHERE other.generation_id = a.generation_id AND other.id <> a.id
            AND other.status NOT IN ('failed','cancelled'))
    FOR UPDATE OF a FOR SHARE OF p, pa, c, res, h
""")
RECONCILE_RESUME_ATTEMPT = text("""
    UPDATE generation.generation_attempts SET status = 'processing', error_code = NULL,
        fence = fence + 1, worker_service_id = NULL, worker_auth_version = NULL,
        worker_instance_id = NULL, lease_expires_at = NULL, poll_claimed_at = NULL,
        media_claimed_at = NULL, next_poll_at = clock_timestamp()
    WHERE id = :attempt_id AND status = 'unknown' AND fence = :fence
    RETURNING fence
""")
RECONCILE_RESUME_GENERATION = text("""
    UPDATE generation.generations SET status = 'processing', error_code = NULL,
        state_version = state_version + 1, updated_at = clock_timestamp()
    WHERE id = :generation_id AND status = 'needs_reconciliation'
      AND state_version = :state_version
    RETURNING state_version
""")
AUDIT_MANUAL_RECONCILIATION = text("""
    INSERT INTO security.audit_log
        (id, actor_type, actor_id, action, resource_type, resource_id, metadata)
    VALUES (:id, 'user', :actor, 'attempt.resume_polling', 'generation_attempt',
        :attempt, :metadata)
""").bindparams(bindparam("metadata", type_=JSONB))


# Typed snapshot of the terminal transaction. Capture/release is performed
# by WalletService in the same UoW; a failed settlement rolls this outbox back.
SETTLEMENT_TERMINAL_FACTS = text("""
    SELECT g.user_id AS user_ref, g.model_id, a.provider_id, a.account_id, g.operation,
        g.quoted_price AS quoted_credits,
        CASE WHEN g.status = 'completed' THEN g.quoted_price ELSE 0 END AS captured_credits,
        CASE WHEN a.created_at >= g.created_at THEN
            floor(extract(epoch FROM (a.created_at - g.created_at)) * 1000)::bigint
        END AS queue_latency_ms,
        CASE WHEN g.finished_at >= g.created_at THEN
            floor(extract(epoch FROM (g.finished_at - g.created_at)) * 1000)::bigint
        END AS duration_ms,
        CASE WHEN a.finished_at >= a.created_at THEN
            floor(extract(epoch FROM (a.finished_at - a.created_at)) * 1000)::bigint
        END AS attempt_duration_ms,
        g.error_code
    FROM generation.generations g
    JOIN generation.generation_attempts a ON a.generation_id = g.id
    WHERE g.id = :generation_id AND a.id = :attempt_id
      AND g.status IN ('completed', 'failed', 'cancelled')
""")
