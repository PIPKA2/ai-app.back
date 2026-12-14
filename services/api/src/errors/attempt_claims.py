class AttemptClaimError(Exception):
    pass


class AttemptClaimUnavailable(AttemptClaimError):
    pass


class SubmitIntentDenied(AttemptClaimError):
    """No new submission permission was issued."""


class SubmitReceiptDenied(AttemptClaimError):
    """Receipt is incompatible with the durable attempt binding."""


class PollClaimDenied(AttemptClaimError):
    pass


class PollReceiptDenied(AttemptClaimError):
    pass


class MediaClaimDenied(AttemptClaimError):
    pass


class InvalidMediaUpload(AttemptClaimError):
    pass


class MediaUploadTooLarge(AttemptClaimError):
    pass


class MediaUploadBusy(AttemptClaimError):
    pass
