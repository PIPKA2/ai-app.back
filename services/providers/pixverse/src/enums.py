from enum import IntEnum


class PixverseTaskStatus(IntEnum):
    """Documented v2 status codes; never reuse legacy status mapping."""

    COMPLETED = 1
    GENERATING = 5
    MODERATION_FAILED = 7
    FAILED = 8
