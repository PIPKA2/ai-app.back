from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from ai_api.clients.apphud import ApphudCustomerClient
from ai_api.errors.apphud import ApphudInvalidSnapshot, ApphudUnavailable
from ai_api.services.apphud import eligible_subscriptions
from ai_api.types.dtos.apphud import ApphudCustomer
from pydantic import SecretStr


def subscription(**kwargs: object) -> dict[str, object]:
    return {
        "id": "sub1",
        "product_id": "premium",
        "status": "regular",
        "environment": "production",
        "store": "app_store",
        "started_at": "2026-12-01T00:00:00Z",
        "expires_at": "2027-01-01T00:00:00Z",
        "autorenew_enabled": False,
        "original_transaction_id": "sensitive-purchase-ref",
        **kwargs,
    }


@pytest.mark.asyncio
async def test_read_only_customers_api() -> None:
    user_id = uuid4()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.host == "api.apphud.com"
        assert request.url.path == "/v1/customers"
        assert request.url.params["api_key"] == "fixture-only" and request.url.params[
            "user_id"
        ] == str(user_id)
        return httpx.Response(
            200,
            json={
                "data": {
                    "results": {
                        "user_id": str(user_id),
                        "devices": [{"push_token": "secret"}],
                        "subscriptions": [subscription()],
                    }
                },
                "errors": None,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        snapshot = await ApphudCustomerClient(
            client=client, api_key=SecretStr("fixture-only")
        ).fetch(user_id=user_id)
    assert (
        "sensitive-purchase-ref" not in snapshot.model_dump_json()
        and "push_token" not in snapshot.model_dump_json()
    )
    eligible = eligible_subscriptions(snapshot, at=datetime(2026, 12, 14, tzinfo=UTC))
    assert len(eligible) == 1 and not eligible[0].autorenew_enabled


@pytest.mark.parametrize(
    "overrides",
    [
        {"environment": "sandbox"},
        {"status": "refunded"},
        {"status": "unknown"},
        {"status": "expired"},
        {"expires_at": None},
        {"expires_at": "2026-12-14T00:00:00Z"},
    ],
)
def test_eligibility_fails_closed(overrides: dict[str, object]) -> None:
    snapshot = ApphudCustomer.model_validate(
        {"user_id": str(uuid4()), "subscriptions": [subscription(**overrides)]}
    )
    assert not eligible_subscriptions(snapshot, at=datetime(2026, 12, 14, tzinfo=UTC))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expected",
    [(503, ApphudUnavailable), (200, ApphudInvalidSnapshot), (302, ApphudUnavailable)],
)
async def test_bad_vendor_response_never_grants_entitlement(
    status: int, expected: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            json={
                "data": {"results": {"user_id": "wrong-user", "subscriptions": []}},
                "errors": None,
            },
            headers={"Location": "https://example.test"},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        with pytest.raises(expected) as err:
            await ApphudCustomerClient(client=client, api_key=SecretStr("fixture-only")).fetch(
                user_id=uuid4()
            )
        assert "fixture-only" not in str(err.value)
