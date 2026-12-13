class SubscriptionError(Exception):
    pass


class SubscriptionConflict(SubscriptionError):
    pass


class InvalidSubscriptionOperation(SubscriptionError):
    pass


class SubscriptionUnavailable(SubscriptionError):
    pass
