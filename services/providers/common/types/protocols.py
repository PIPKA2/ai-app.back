from typing import Protocol

from ai_types.dtos.v1.manifest import ProviderManifest
from ai_types.dtos.v1.messages import SubmitPayload

from .dtos import AccountResult, CredentialContext, PollResult, SubmitResult


class ProviderAdapter(Protocol):
    async def submit(
        self, request: SubmitPayload, credential: CredentialContext, idempotency_key: str,
    ) -> SubmitResult: ...

    async def poll(self, external_task_id: str, credential: CredentialContext) -> PollResult: ...

    async def cancel(self, external_task_id: str, credential: CredentialContext) -> PollResult: ...

    async def check_account(self, credential: CredentialContext) -> AccountResult: ...

    def manifest(self) -> ProviderManifest: ...
