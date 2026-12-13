class OutboxError(Exception):
    pass


class OutboxUnavailable(OutboxError):
    pass


class OutboxPublishFailed(OutboxError):
    pass


class InvalidOutboxMessage(OutboxError):
    pass
