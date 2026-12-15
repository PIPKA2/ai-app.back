"""Immutable API defaults and error mapping; runtime resources use DI."""

from collections.abc import Mapping
from types import MappingProxyType

from ai_storage.keys import MediaFormat
from ai_types.enums.polling import PollState

from ..errors.analytics import AnalyticsReportTooLarge, AnalyticsUnavailable
from ..errors.assets import AssetUnavailable
from ..errors.attempt_claims import (
    AttemptClaimUnavailable,
    InvalidMediaUpload,
    MediaClaimDenied,
    MediaUploadBusy,
    MediaUploadTooLarge,
    PollClaimDenied,
    PollReceiptDenied,
    SubmitIntentDenied,
    SubmitReceiptDenied,
)
from ..errors.billing import (
    BillingConflict,
    BillingUnavailable,
    InsufficientCredits,
    InvalidBillingOperation,
)
from ..errors.catalog_admin import CatalogConflict, CatalogUnavailable, InvalidCatalogOperation
from ..errors.credential_broker import (
    AccountAuthenticationRequired,
    CredentialBrokerUnavailable,
    CredentialClaimDenied,
)
from ..errors.generation import (
    GenerationConflict,
    GenerationLimitReached,
    GenerationUnavailable,
    InvalidGeneration,
    QuoteChanged,
)
from ..errors.identity import (
    APIKeyLimitReached,
    AuthUnavailable,
    IdentityConflict,
    InvalidCredentials,
    InvalidSession,
    PermissionDenied,
    RateLimited,
    ResourceNotFound,
)
from ..errors.provider_accounts import (
    InvalidProviderAccount,
    ProviderAccountConflict,
    ProviderAccountNotFound,
    ProviderAccountUnavailable,
)
from ..errors.registry import (
    InvalidManifest,
    RegistryConflict,
    RegistryError,
    RegistryLeaseExpired,
    RegistryPermissionDenied,
    RegistryUnavailable,
)
from ..errors.service_auth import (
    InvalidServiceCredentials,
    InvalidServiceSession,
    ServiceAuthUnavailable,
    ServiceIdentityConflict,
    ServiceIdentityNotFound,
    ServiceRateLimited,
)
from ..errors.subscriptions import (
    InvalidSubscriptionOperation,
    SubscriptionConflict,
    SubscriptionUnavailable,
)
from ..errors.support_admin import ManualReconciliationConflict, SupportReadUnavailable
from ..types.dataclasses.errors import ErrorSpec
from ..types.dataclasses.polling import PollTransition
from ..types.enums.generation import GenerationStatus
from ..types.enums.providers import ProviderAccountStatus, ProviderAuthType

# Identity and session policy
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST = 65_536
ARGON2_PARALLELISM = 2
PASSWORD_HASH_CONCURRENCY = 4
# Fixed dummy verifier for nonexistent/passwordless users; not a credential.
DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=2$8jfz9/eGGOpT5dFW17LOuw"
    "$2LCkR/uk+MnYiKJA58I3/dIOSltEr6rnG6Ph2hOXN08"
)
ACCESS_TTL = 15 * 60
REFRESH_TTL = 30 * 86400
SESSION_TTL = 90 * 86400
KEY_PREFIX = "aik_"
API_KEY_LIMIT = 20
API_KEY_MAX_DAYS = 365
AUTH_RATE_WINDOW = 60
AUTH_IP_RATE_LIMIT = 30
AUTH_EMAIL_RATE_LIMIT = 10
USER_SESSION_PREFIX = "auth:v1:user:"
TOKEN_BYTES = 32
TOKEN_LENGTH = 43
API_KEY_DEFAULT_DAYS = 90


# Service sessions (separate from users and provider tokens)
SERVICE_AUTH_PREFIX = "auth:v1:service:"
SERVICE_ACCESS_PREFIX = "svc_"
SERVICE_REFRESH_PREFIX = "svr_"
SERVICE_ACCESS_TTL = 5 * 60
SERVICE_REFRESH_TTL = 60 * 60
SERVICE_SESSION_TTL = 8 * 60 * 60
SERVICE_AUTH_RATE_LIMIT = 30
SERVICE_AUTH_RATE_WINDOW = 60


# Credential encryption
AES_KEY_BYTES = 32
GCM_NONCE_BYTES = 12
CREDENTIAL_SCHEMA_VERSION = 1
CREDENTIAL_ALGORITHM = "AES-256-GCM"
MAX_CREDENTIAL_BYTES = 65536
CREDENTIAL_FIELDS = ("username", "password", "api_key", "client_id", "client_secret")


# Billing policy
MAX_CREDIT_BALANCE = 2**63 - 1
MAX_ADJUSTMENT_REASON_LENGTH = 500
MAX_IDEMPOTENCY_KEY_LENGTH = 128
MAX_LEDGER_PAGE_SIZE = 100
DEFAULT_LEDGER_PAGE_SIZE = 50


MAX_SUBSCRIPTION_PAGE_SIZE = 100
DEFAULT_SUBSCRIPTION_PAGE_SIZE = 50
MAX_MANUAL_SUBSCRIPTION_DAYS = 366


# Generation lifecycle
TERMINAL_STATES = frozenset(
    {
        GenerationStatus.COMPLETED,
        GenerationStatus.FAILED,
        GenerationStatus.CANCELLED,
        GenerationStatus.EXPIRED,
    }
)


# HTTP error specifications
INVALID_AUTH = ErrorSpec(
    status_code=401,
    code="INVALID_AUTH",
    message="Invalid credentials or session",
    headers=(("WWW-Authenticate", "Bearer"),),
)
INTERNAL_ERROR = ErrorSpec(status_code=500, code="INTERNAL_ERROR", message="Internal error")
VALIDATION_ERROR = ErrorSpec(status_code=422, code="VALIDATION_ERROR", message="Invalid request")
ANALYTICS_QUERY_CONCURRENCY = 4
ANALYTICS_MAX_REPORT_ROWS = 1000
ANALYTICS_MAX_WINDOW_DAYS = 31
ANALYTICS_QUERY_TIMEOUT = 15

ERROR_MAPPING: Mapping[type[object], ErrorSpec] = MappingProxyType(
    {
        ManualReconciliationConflict: ErrorSpec(
            status_code=409,
            code="RECONCILIATION_CONFLICT",
            message="Attempt is not eligible for verified polling recovery",
        ),
        SupportReadUnavailable: ErrorSpec(
            status_code=503, code="SUPPORT_READ_UNAVAILABLE", message="Support read unavailable"
        ),
        AnalyticsUnavailable: ErrorSpec(
            status_code=503, code="ANALYTICS_UNAVAILABLE", message="Analytics unavailable"
        ),
        AnalyticsReportTooLarge: ErrorSpec(
            status_code=422, code="ANALYTICS_REPORT_TOO_LARGE", message="Narrow report interval"
        ),
        AttemptClaimUnavailable: ErrorSpec(
            status_code=503, code="ATTEMPT_UNAVAILABLE", message="Attempt unavailable"
        ),
        InvalidMediaUpload: ErrorSpec(
            status_code=422, code="INVALID_MEDIA_UPLOAD", message="Invalid media upload"
        ),
        MediaUploadTooLarge: ErrorSpec(
            status_code=413, code="MEDIA_UPLOAD_TOO_LARGE", message="Media upload exceeds limit"
        ),
        MediaUploadBusy: ErrorSpec(
            status_code=503, code="MEDIA_UPLOAD_BUSY", message="Media upload capacity exhausted"
        ),
        MediaClaimDenied: ErrorSpec(
            status_code=409, code="MEDIA_CLAIM_DENIED", message="Media claim not authorized"
        ),
        PollClaimDenied: ErrorSpec(
            status_code=409, code="POLL_CLAIM_DENIED", message="Poll claim not authorized"
        ),
        PollReceiptDenied: ErrorSpec(
            status_code=409, code="POLL_RECEIPT_DENIED", message="Poll receipt not accepted"
        ),
        SubmitReceiptDenied: ErrorSpec(
            status_code=409, code="SUBMIT_RECEIPT_DENIED", message="Receipt not accepted"
        ),
        CredentialClaimDenied: ErrorSpec(
            status_code=403, code="CREDENTIAL_CLAIM_DENIED", message="Credential claim denied"
        ),
        AccountAuthenticationRequired: ErrorSpec(
            status_code=409, code="ACCOUNT_AUTH_REQUIRED", message="Account authentication required"
        ),
        CredentialBrokerUnavailable: ErrorSpec(
            status_code=503, code="CREDENTIAL_UNAVAILABLE", message="Credentials unavailable"
        ),
        SubmitIntentDenied: ErrorSpec(
            status_code=409, code="SUBMIT_INTENT_DENIED", message="No new submission permission"
        ),
        InvalidCatalogOperation: ErrorSpec(
            status_code=422, code="INVALID_CATALOG_OPERATION", message="Invalid catalog operation"
        ),
        CatalogConflict: ErrorSpec(
            status_code=409, code="CATALOG_CONFLICT", message="Conflicting catalog operation"
        ),
        CatalogUnavailable: ErrorSpec(
            status_code=503, code="CATALOG_UNAVAILABLE", message="Catalog unavailable"
        ),
        AssetUnavailable: ErrorSpec(
            status_code=503, code="ASSET_UNAVAILABLE", message="Asset unavailable"
        ),
        InvalidGeneration: ErrorSpec(
            status_code=422,
            code="INVALID_GENERATION",
            message="Invalid generation request or unsupported route",
        ),
        QuoteChanged: ErrorSpec(
            status_code=409, code="QUOTE_CHANGED", message="Request a new quote"
        ),
        GenerationConflict: ErrorSpec(
            status_code=409, code="GENERATION_CONFLICT", message="Conflicting generation operation"
        ),
        GenerationLimitReached: ErrorSpec(
            status_code=429, code="GENERATION_LIMIT", message="Generation limit reached"
        ),
        GenerationUnavailable: ErrorSpec(
            status_code=503, code="GENERATION_UNAVAILABLE", message="Generation unavailable"
        ),
        ProviderAccountNotFound: ErrorSpec(
            status_code=404,
            code="PROVIDER_ACCOUNT_NOT_FOUND",
            message="Provider, account or model not found",
        ),
        ProviderAccountConflict: ErrorSpec(
            status_code=409,
            code="PROVIDER_ACCOUNT_CONFLICT",
            message="Conflicting provider account operation",
        ),
        InvalidProviderAccount: ErrorSpec(
            status_code=422,
            code="INVALID_PROVIDER_ACCOUNT",
            message="Invalid provider account operation",
        ),
        ProviderAccountUnavailable: ErrorSpec(
            status_code=503,
            code="PROVIDER_ACCOUNT_UNAVAILABLE",
            message="Provider account management unavailable",
        ),
        ServiceIdentityConflict: ErrorSpec(
            status_code=409,
            code="SERVICE_IDENTITY_CONFLICT",
            message="Service identity already exists",
        ),
        ServiceIdentityNotFound: ErrorSpec(
            status_code=404,
            code="SERVICE_IDENTITY_NOT_FOUND",
            message="Provider or service not found",
        ),
        InvalidServiceCredentials: INVALID_AUTH,
        InvalidServiceSession: INVALID_AUTH,
        ServiceAuthUnavailable: ErrorSpec(
            status_code=503,
            code="SERVICE_AUTH_UNAVAILABLE",
            message="Service authentication unavailable",
        ),
        ServiceRateLimited: ErrorSpec(
            status_code=429,
            code="SERVICE_RATE_LIMITED",
            message="Too many requests",
            headers=(("Retry-After", str(SERVICE_AUTH_RATE_WINDOW)),),
        ),
        RegistryConflict: ErrorSpec(
            status_code=409,
            code="REGISTRY_CONFLICT",
            message="Conflicting registry lease or manifest",
        ),
        RegistryLeaseExpired: ErrorSpec(
            status_code=409, code="REGISTRY_LEASE_EXPIRED", message="Registry lease expired"
        ),
        RegistryPermissionDenied: ErrorSpec(
            status_code=403, code="REGISTRY_FORBIDDEN", message="Insufficient service permissions"
        ),
        RegistryUnavailable: ErrorSpec(
            status_code=503, code="REGISTRY_UNAVAILABLE", message="Registry unavailable"
        ),
        InvalidManifest: ErrorSpec(
            status_code=422, code="INVALID_MANIFEST", message="Invalid provider manifest"
        ),
        SubscriptionConflict: ErrorSpec(
            status_code=409,
            code="SUBSCRIPTION_CONFLICT",
            message="Conflicting subscription operation",
        ),
        InvalidSubscriptionOperation: ErrorSpec(
            status_code=422,
            code="INVALID_SUBSCRIPTION_OPERATION",
            message="Invalid subscription operation",
        ),
        SubscriptionUnavailable: ErrorSpec(
            status_code=503, code="SUBSCRIPTION_UNAVAILABLE", message="Subscriptions unavailable"
        ),
        InsufficientCredits: ErrorSpec(
            status_code=409,
            code="INSUFFICIENT_CREDITS",
            message="Insufficient credits",
        ),
        BillingConflict: ErrorSpec(
            status_code=409,
            code="BILLING_CONFLICT",
            message="Conflicting billing operation",
        ),
        InvalidBillingOperation: ErrorSpec(
            status_code=422,
            code="INVALID_BILLING_OPERATION",
            message="Invalid billing operation",
        ),
        BillingUnavailable: ErrorSpec(
            status_code=503,
            code="BILLING_UNAVAILABLE",
            message="Billing unavailable",
        ),
        InvalidCredentials: INVALID_AUTH,
        InvalidSession: INVALID_AUTH,
        IdentityConflict: ErrorSpec(
            status_code=409,
            code="IDENTITY_CONFLICT",
            message="Unable to register account",
        ),
        PermissionDenied: ErrorSpec(
            status_code=403,
            code="FORBIDDEN",
            message="Insufficient permissions",
        ),
        ResourceNotFound: ErrorSpec(
            status_code=404,
            code="NOT_FOUND",
            message="Resource not found",
        ),
        APIKeyLimitReached: ErrorSpec(
            status_code=409,
            code="API_KEY_LIMIT",
            message="API key limit reached",
        ),
        RateLimited: ErrorSpec(
            status_code=429,
            code="RATE_LIMITED",
            message="Too many requests",
            headers=(("Retry-After", str(AUTH_RATE_WINDOW)),),
        ),
        AuthUnavailable: ErrorSpec(
            status_code=503,
            code="AUTH_UNAVAILABLE",
            message="Authentication unavailable",
        ),
    }
)


# Live registry; TTLs are enforced by Redis Runtime rather than worker clocks.
REGISTRY_PREFIX = "registry:v1:instances:"
REGISTRY_TTL = 30
REGISTRY_HEARTBEAT_INTERVAL = 10
REGISTRY_SCAN_COUNT = 100
REGISTRY_MAX_SCAN_PAGES = 100
REGISTRY_MAX_INSTANCES = 1000
REGISTRY_MANIFEST_MAX_BYTES = 128 * 1024
REGISTRY_SCHEMA_MAX_DEPTH = 16
REGISTRY_SCHEMA_MAX_NODES = 4096

# Lua return codes are operation-specific (zero is not always a failure).
REGISTRY_REGISTER_ERRORS: Mapping[int, type[RegistryError]] = MappingProxyType(
    {
        -1: RegistryConflict,
    }
)
REGISTRY_HEARTBEAT_ERRORS: Mapping[int, type[RegistryError]] = MappingProxyType(
    {
        -1: RegistryConflict,
        0: RegistryLeaseExpired,
    }
)
REGISTRY_UNREGISTER_ERRORS: Mapping[int, type[RegistryError]] = MappingProxyType(
    {
        -1: RegistryConflict,
    }
)
REGISTRY_REGISTER_SUCCESS = frozenset({1})
REGISTRY_UNREGISTER_SUCCESS = frozenset({0, 1})

# Admin management cannot activate an account before a verified health check.
ADMIN_ACCOUNT_STATUSES = frozenset(
    {
        ProviderAccountStatus.PENDING,
        ProviderAccountStatus.DISABLED,
        ProviderAccountStatus.DRAINING,
    }
)
PROVIDER_AUTH_FIELDS: Mapping[ProviderAuthType, frozenset[str]] = MappingProxyType(
    {
        ProviderAuthType.PASSWORD: frozenset({"username", "password"}),
        ProviderAuthType.API_KEY: frozenset({"api_key"}),
        ProviderAuthType.CLIENT_CREDENTIALS: frozenset({"client_id", "client_secret"}),
    }
)
PROVIDER_ACCOUNT_MAX_CONCURRENCY = 100
PROVIDER_ACCOUNT_MAX_PAGE_SIZE = 100
PROVIDER_ACCOUNT_IMPORT_LIMIT = 100
QUEUE_MONITOR_CONCURRENCY = 4
QUEUE_MONITOR_TIMEOUT = 10
QUEUE_MONITOR_ANALYTICS = "generation.analytics.v1"

# Stage 08 admission policy (text-only fixed credit prices).
CATALOG_MAX_ROUTES = 200
GENERATION_MAX_PAYLOAD_BYTES = 16_384
GENERATION_MAX_PROMPT_LENGTH = 4_000
GENERATION_MAX_PARAMETERS = 32
GENERATION_DEADLINE_SECONDS = 3600
DEFAULT_GENERATION_PENDING_LIMIT = 20
DEFAULT_GENERATION_DAILY_CREDITS = 10_000
GENERATION_PAGE_SIZE = 50
GENERATION_MAX_PAGE_SIZE = 100
GENERATION_TEXT_OPERATIONS = frozenset({"text-to-image", "text-to-video"})

# Dispatcher admission is conservative until account health and quota adapters exist.
DISPATCH_BATCH_SIZE = 20
DISPATCH_BACKOFF_SECONDS = 10
DISPATCH_HEALTH_MAX_AGE_SECONDS = 120

# The relay is at-least-once. A lease covers only one bounded publish attempt.
OUTBOX_BATCH_SIZE = 20
OUTBOX_LEASE_SECONDS = 30
OUTBOX_PUBLISH_TIMEOUT = 5
OUTBOX_RETRY_BASE_SECONDS = 2
OUTBOX_RETRY_MAX_SECONDS = 300
OUTBOX_MAX_BACKOFF_EXPONENT = 8
OUTBOX_MAX_BODY_BYTES = 128 * 1024
OUTBOX_COMMAND_EXCHANGE = "generation.commands.v1"
OUTBOX_EVENT_EXCHANGE = "generation.events.v1"
OUTBOX_EVENT_TYPES = frozenset(
    {
        "billing.ledger.recorded",
        "provider.cost.recorded",
        "provider.health.observed",
        "generation.created",
        "generation.dispatched",
        "generation.submitting",
        "generation.processing",
        "generation.uploading",
        "generation.needs_reconciliation",
        "generation.completed",
        "generation.failed",
        "generation.cancelled",
    }
)

# Claim ownership is durable, but no upstream submit is allowed until intent.
ATTEMPT_CLAIM_LEASE_SECONDS = 30
ATTEMPT_INBOX_CONSUMER = "attempt.submit.v1"

# A bounded intent lease; expired uncertain submissions are quarantined.
ATTEMPT_SUBMIT_LEASE_SECONDS = 30
ATTEMPT_RECOVERY_BATCH_SIZE = 20

# A confirmed task is eligible for its first status check after this delay.
ATTEMPT_FIRST_POLL_SECONDS = 5

# Read-only poll leases. No financial settlement on observation.
POLL_LEASE_SECONDS = 30
MEDIA_LEASE_SECONDS = 180
MEDIA_UPLOAD_READ_TIMEOUT = 20
MEDIA_UPLOAD_CONCURRENCY = 1
POLL_INTERVAL_SECONDS = 10

POLL_TRANSITIONS = MappingProxyType(
    {
        PollState.PROCESSING: PollTransition(
            attempt_status="processing", generation_status="processing"
        ),
        PollState.SUCCEEDED: PollTransition(
            attempt_status="uploading", generation_status="uploading"
        ),
        PollState.FAILED: PollTransition(
            attempt_status="unknown",
            generation_status="needs_reconciliation",
            error_code="UPSTREAM_FAILED",
        ),
        PollState.CANCELLED: PollTransition(
            attempt_status="unknown",
            generation_status="needs_reconciliation",
            error_code="UPSTREAM_CANCELLED",
        ),
        PollState.UNKNOWN: PollTransition(
            attempt_status="unknown",
            generation_status="needs_reconciliation",
            error_code="UPSTREAM_STATUS_UNKNOWN",
        ),
    }
)


MEDIA_OPERATION_CONTENT_TYPES = MappingProxyType(
    {
        "text-to-image": "image/png",
        "text-to-video": "video/mp4",
    }
)


SETTLEMENT_BATCH_SIZE = 20
SETTLEMENT_MAX_OUTPUTS = 16
SETTLEMENT_MAX_BYTES = 64 * 1024 * 1024


SETTLEMENT_FAILURE_STATES = MappingProxyType(
    {
        PollState.FAILED: GenerationStatus.FAILED,
        PollState.CANCELLED: GenerationStatus.CANCELLED,
    }
)

ASSET_DOWNLOAD_TTL = 300
ASSET_OUTPUT_FORMATS = MappingProxyType(
    {
        ("image", "image/png"): MediaFormat.PNG,
        ("video", "video/mp4"): MediaFormat.MP4,
    }
)
