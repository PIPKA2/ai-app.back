from enum import StrEnum


class ClaimDisposition(StrEnum):
    CLAIMED = 'claimed'
    DUPLICATE = 'duplicate'
    RETRY = 'retry'
    REJECT = 'reject'
