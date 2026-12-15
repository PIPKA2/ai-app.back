from datetime import datetime
from typing import Literal

from ..errors.apphud import ApphudInvalidSnapshot
from ..types.dtos.apphud import ApphudCustomer, ApphudSubscription


# No entitlement is granted from a webhook payload or mobile-client assertion.
# Unknown vendor states or unbounded expiry require reconciliation, not a guess.
def eligible_subscriptions(
    customer: ApphudCustomer,
    *,
    at: datetime,
    environment: Literal["sandbox", "production"] = "production",
) -> tuple[ApphudSubscription, ...]:
    if at.utcoffset() is None:
        raise ApphudInvalidSnapshot()
    seen: set[str] = set()
    eligible = []
    for item in customer.subscriptions:
        if item.id in seen:
            raise ApphudInvalidSnapshot()
        seen.add(item.id)
        if (
            item.environment == environment
            and item.status in {"trial", "intro", "promo", "regular", "promotional"}
            and item.expires_at is not None
            and item.started_at <= at < item.expires_at
        ):
            eligible.append(item)
    return tuple(eligible)
