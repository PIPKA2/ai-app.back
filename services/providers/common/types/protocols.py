from typing import Protocol

from ai_types.dtos.v1.messages import SubmitPayload

from .dtos import CredentialContext, PollResult, SubmitResult


class ProviderAdapter(Protocol):
    async def submit(
        self, request: SubmitPayload, credential: CredentialContext, idempotency_key: str,
    ) -> SubmitResult: ...

    async def poll(self, external_task_id: str, credential: CredentialContext) -> PollResult: ...
