from types import MappingProxyType

from .errors import ControlConflict, ControlRejected, ControlUnauthorized

CONTROL_EXCHANGE = "/internal/v1/auth/exchange"
CONTROL_REFRESH = "/internal/v1/auth/refresh"
CONTROL_REGISTER = "/internal/v1/registry/register"
CONTROL_HEARTBEAT = "/internal/v1/registry/heartbeat"
CONTROL_UNREGISTER = "/internal/v1/registry/unregister"
CONTROL_TIMEOUT = 5.0
CONTROL_REFRESH_MARGIN = 20.0
WORKER_HEARTBEAT_INTERVAL = 10.0
WORKER_LEASE_TTL = 30.0
WORKER_LEASE_MARGIN = 5.0
CONTROL_STATUS_ERRORS = MappingProxyType(
    {
        400: ControlRejected,
        401: ControlUnauthorized,
        403: ControlUnauthorized,
        404: ControlRejected,
        409: ControlConflict,
        413: ControlRejected,
        422: ControlRejected,
    }
)

# Consumer transport: operator-provisioned quorum queues and bounded delivery.
COMMAND_EXCHANGE = "generation.commands.v1"
COMMAND_MAX_BODY_BYTES = 128 * 1024
COMMAND_PREFETCH = 4
COMMAND_GRACEFUL_TIMEOUT = 10.0

CONTROL_CLAIM = "/internal/v1/attempts/claim"
CONTROL_SUBMIT_INTENT = "/internal/v1/attempts/submit-intent"
CONTROL_SUBMIT_CREDENTIALS = "/internal/v1/attempts/submit-credentials"
CONTROL_SUBMIT_RECEIPT = "/internal/v1/attempts/submit-receipt"

# Conservative bound relative to the 30-second server submit lease.
SUBMIT_EXECUTION_BUDGET = 25.0
SUBMIT_UPSTREAM_TIMEOUT = 10.0

CONTROL_MEDIA_CLAIM = "/internal/v1/attempts/media-claim"
CONTROL_MEDIA_CREDENTIALS = "/internal/v1/attempts/media-credentials"
CONTROL_MEDIA_STAGE = "/internal/v1/attempts/media-stage"
CONTROL_MEDIA_STAGE_TIMEOUT = 120.0
MEDIA_STAGE_EXECUTION_BUDGET = 175.0
MEDIA_UPLOAD_CHUNK_BYTES = 64 * 1024

CONTROL_POLL_CLAIM = "/internal/v1/attempts/poll-claim"
CONTROL_POLL_CREDENTIALS = "/internal/v1/attempts/poll-credentials"
CONTROL_POLL_RECEIPT = "/internal/v1/attempts/poll-receipt"
POLL_EXECUTION_BUDGET = 25.0
POLL_UPSTREAM_TIMEOUT = 10.0

# Bounded read-only media acquisition, no arbitrary result URLs.
MEDIA_MAX_BYTES = 64 * 1024 * 1024
MEDIA_CONTENT_TYPES = frozenset({"image/png", "video/mp4"})
MEDIA_EXECUTION_BUDGET = 50.0
MEDIA_DOWNLOAD_TIMEOUT = 15.0
