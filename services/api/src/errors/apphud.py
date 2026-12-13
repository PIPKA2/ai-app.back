class ApphudError(Exception):
    """Safe Apphud integration failure; never contains vendor response or key."""


class ApphudUnavailable(ApphudError):
    pass


class ApphudInvalidSnapshot(ApphudError):
    pass
