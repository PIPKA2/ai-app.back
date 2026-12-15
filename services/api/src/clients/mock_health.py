from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ..types.dataclasses.account_health import HealthObservation


class MockAccountResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    available: bool
    balance: int = Field(ge=0, lt=10**16)
    unit: str


class MockAccountProbe:
    def __init__(self, *, client: httpx.AsyncClient) -> None:
        self._client = client

    async def check(self, *, account_id: UUID, api_key: SecretStr) -> HealthObservation:
        response = await self._client.get(
            "/v1/account",
            headers={
                "X-Mock-Account": str(account_id),
                "X-Mock-Key": api_key.get_secret_value(),
            },
            follow_redirects=False,
        )
        if response.status_code in (401, 403):
            return HealthObservation(available=False, cooldown_seconds=300)
        if response.status_code == 429:
            retry = response.headers.get("Retry-After", "")
            seconds = (
                int(retry) if retry.isascii() and retry.isdecimal() and len(retry) <= 6 else 60
            )
            return HealthObservation(available=False, cooldown_seconds=max(30, min(seconds, 300)))
        response.raise_for_status()
        result = MockAccountResponse.model_validate_json(response.content)
        return HealthObservation(
            available=result.available, balance=result.balance, unit=result.unit
        )
