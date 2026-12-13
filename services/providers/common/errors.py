class ProviderError(Exception):
    """Normalized, safe upstream failure without request data or credentials."""


class ProviderOutcomeUnknown(ProviderError):
    """Upstream might have accepted a mutating operation; reconcile before retry."""


class ProviderUnavailable(ProviderError):
    pass


class ProviderRejected(ProviderError):
    pass


class ProviderUnauthorized(ProviderError):
    pass


class ProviderRateLimited(ProviderError):
    pass


class ControlError(Exception):
    """Safe internal control failure without HTTP bodies or credentials."""


class ControlUnauthorized(ControlError):
    pass


class ControlRejected(ControlError):
    pass


class ControlConflict(ControlError):
    pass


class ControlUnavailable(ControlError):
    pass


class WorkerLeaseLost(ControlError):
    pass
