from enum import StrEnum


class GenerationStatus(StrEnum):
    QUEUED = "queued"
    DISPATCHED = "dispatched"
    SUBMITTING = "submitting"
    PROCESSING = "processing"
    UPLOADING = "uploading"
    RETRY_WAIT = "retry_wait"
    CANCEL_REQUESTED = "cancel_requested"
    NEEDS_RECONCILIATION = "needs_reconciliation"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


TERMINAL_STATES = frozenset({
    GenerationStatus.COMPLETED, GenerationStatus.FAILED,
    GenerationStatus.CANCELLED, GenerationStatus.EXPIRED,
})
