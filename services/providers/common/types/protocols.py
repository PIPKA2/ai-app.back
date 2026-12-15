from typing import Protocol
from uuid import UUID

from ai_types.dtos.v1.attempts import (
    SubmitCredentialRequest,
    SubmitCredentialResponse,
    SubmitIntentRequest,
    SubmitIntentResponse,
    SubmitReceiptRequest,
    SubmitReceiptResponse,
)
from ai_types.dtos.v1.manifest import ProviderManifest
from ai_types.dtos.v1.media import MediaClaimRequest, MediaClaimResponse, MediaStageResponse
from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from ai_types.dtos.v1.polling import (
    PollClaimRequest,
    PollClaimResponse,
    PollReceiptRequest,
    PollReceiptResponse,
)
from ai_types.enums.claims import ClaimDisposition

from .dtos import (
    AccountResult,
    CredentialContext,
    DownloadedMedia,
    MediaBatch,
    PollResult,
    SubmitResult,
)


class ProviderAdapter(Protocol):
    async def submit(
        self,
        request: SubmitPayload,
        credential: CredentialContext,
        idempotency_key: str,
    ) -> SubmitResult: ...

    async def poll(self, external_task_id: str, credential: CredentialContext) -> PollResult: ...

    async def cancel(self, external_task_id: str, credential: CredentialContext) -> PollResult: ...

    async def check_account(self, credential: CredentialContext) -> AccountResult: ...

    def manifest(self) -> ProviderManifest: ...


class DurableCommandHandler(Protocol):
    async def accept(self, *, command: SubmitCommand, instance_id: UUID) -> ClaimDisposition:
        """Return CLAIMED/DUPLICATE only after a durable Control-side handoff."""
        ...


class CommandDelivery(Protocol):
    @property
    def body(self) -> bytes: ...

    @property
    def message_id(self) -> str | None: ...

    @property
    def exchange(self) -> str: ...

    @property
    def routing_key(self) -> str | None: ...

    async def ack(self) -> None: ...

    async def reject(self, *, requeue: bool) -> None: ...

    async def nack(self, *, requeue: bool) -> None: ...


class SubmitControl(Protocol):
    async def begin_submit(self, request: SubmitIntentRequest) -> SubmitIntentResponse: ...

    async def submit_credentials(
        self, request: SubmitCredentialRequest
    ) -> SubmitCredentialResponse: ...

    async def record_submission(self, request: SubmitReceiptRequest) -> SubmitReceiptResponse: ...


class PollControl(Protocol):
    async def claim_poll(self, request: PollClaimRequest) -> PollClaimResponse: ...

    async def poll_credentials(
        self, request: SubmitCredentialRequest
    ) -> SubmitCredentialResponse: ...

    async def record_poll(self, request: PollReceiptRequest) -> PollReceiptResponse: ...


class MediaControl(Protocol):
    async def claim_media(self, request: MediaClaimRequest) -> MediaClaimResponse: ...

    async def media_credentials(
        self, request: SubmitCredentialRequest
    ) -> SubmitCredentialResponse: ...

    async def stage_media(self, batch: MediaBatch) -> MediaStageResponse: ...


class MediaProviderAdapter(Protocol):
    async def poll(self, external_task_id: str, credential: CredentialContext) -> PollResult: ...

    async def download_result(
        self,
        *,
        external_task_id: str,
        output_index: int,
        credential: CredentialContext,
        max_bytes: int,
    ) -> DownloadedMedia: ...


class SubmitExecution(Protocol):
    async def execute(self, *, command: SubmitCommand, instance_id: UUID) -> SubmitResult: ...


class BrokerLifecycle(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None: ...


class WorkerAdapter(ProviderAdapter, MediaProviderAdapter, Protocol):
    """Adapter with generation and bounded result acquisition support."""
