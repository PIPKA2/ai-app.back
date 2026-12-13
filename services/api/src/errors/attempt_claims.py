class AttemptClaimError(Exception):
    pass


class AttemptClaimUnavailable(AttemptClaimError):
    pass


class SubmitIntentDenied(AttemptClaimError):
    """No new submission permission was issued."""
