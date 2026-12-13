class BillingError(Exception):
    pass


class InsufficientCredits(BillingError):
    pass


class BillingConflict(BillingError):
    pass


class InvalidBillingOperation(BillingError):
    pass


class BillingUnavailable(BillingError):
    pass
