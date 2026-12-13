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
