import logging
from uuid import UUID

from httpx import AsyncClient, HTTPError
from pydantic import SecretStr, ValidationError

from ..errors.apphud import ApphudInvalidSnapshot, ApphudUnavailable
from ..types.dtos.apphud import ApphudCustomer, ApphudEnvelope


class ApphudCustomerClient:
    """Read-only Customers API. Not wired to the public gateway yet."""

    def __init__(self, *, client: AsyncClient, api_key: SecretStr) -> None:
        self._client = client
        self._api_key = api_key

    async def fetch(self, *, user_id: UUID) -> ApphudCustomer:
        # Apphud requires the key in the query string. Never permit HTTPX/HTTPCore
        # request URL/debug logs for this call. Deployment must also redact tracing.
        if logging.getLogger("httpx").isEnabledFor(logging.INFO) or logging.getLogger(
            "httpcore"
        ).isEnabledFor(logging.DEBUG):
            raise ApphudUnavailable()
        try:
            response = await self._client.get(
                "https://api.apphud.com/v1/customers",
                params={"api_key": self._api_key.get_secret_value(), "user_id": str(user_id)},
                follow_redirects=False,
            )
            response.raise_for_status()
        except HTTPError:
            raise ApphudUnavailable() from None
        try:
            envelope = ApphudEnvelope.model_validate_json(response.content)
        except (ValidationError, ValueError):
            raise ApphudInvalidSnapshot() from None
        customer = envelope.data.results
        if envelope.errors is not None or customer.user_id != str(user_id):
            raise ApphudInvalidSnapshot()
        return customer
