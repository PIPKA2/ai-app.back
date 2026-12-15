import asyncio

from ..types.dataclasses.account_health import HealthObservation
from ..types.protocols.account_health import AccountHealthProbe, AccountHealthRepository
from .credentials import CredentialCipher


class AccountHealthService:
    """Mock-only bounded probe; no financial reservation mutations."""

    def __init__(
        self,
        *,
        repository: AccountHealthRepository,
        probe: AccountHealthProbe,
        cipher: CredentialCipher,
    ) -> None:
        self._repository = repository
        self._probe = probe
        self._cipher = cipher

    async def run_once(self) -> int:
        count = 0
        for candidate in await self._repository.due(limit=20):
            try:
                async with asyncio.timeout(5):
                    secrets = await self._cipher.decrypt(credential=candidate.credential)
                    if secrets.api_key is None:
                        raise ValueError("Missing API key")
                    observation = await self._probe.check(
                        account_id=candidate.credential.scope.account_id,
                        api_key=secrets.api_key,
                    )
            except Exception:
                # A failed check is not evidence of a zero balance or invalid
                # credentials. Disable dispatch eligibility until a fresh check.
                observation = HealthObservation(available=False, cooldown_seconds=30)
            count += int(
                await self._repository.record(
                    candidate=candidate,
                    observation=observation,
                )
            )
        return count
