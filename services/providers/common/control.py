import asyncio
from collections.abc import AsyncIterator
from time import monotonic
from typing import TypeVar
from uuid import UUID

from ai_errors.http import RequestError, ResponseError
from ai_http.base import BaseHTTPClient
from ai_types.dtos.v1.attempts import (
    ClaimRequest,
    ClaimResponse,
    SubmitCredentialRequest,
    SubmitCredentialResponse,
    SubmitIntentRequest,
    SubmitIntentResponse,
    SubmitReceiptRequest,
    SubmitReceiptResponse,
)
from ai_types.dtos.v1.media import MediaClaimRequest, MediaClaimResponse, MediaStageResponse
from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.dtos.v1.polling import (
    PollClaimRequest,
    PollClaimResponse,
    PollReceiptRequest,
    PollReceiptResponse,
)
from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease, RegisterInstance
from ai_types.enums.claims import ClaimDisposition
from pydantic import BaseModel, SecretStr, ValidationError

from .constants import (
    CONTROL_CLAIM,
    CONTROL_EXCHANGE,
    CONTROL_HEARTBEAT,
    CONTROL_MEDIA_CLAIM,
    CONTROL_MEDIA_CREDENTIALS,
    CONTROL_MEDIA_STAGE,
    CONTROL_MEDIA_STAGE_TIMEOUT,
    CONTROL_POLL_CLAIM,
    CONTROL_POLL_CREDENTIALS,
    CONTROL_POLL_RECEIPT,
    CONTROL_REFRESH,
    CONTROL_REFRESH_MARGIN,
    CONTROL_REGISTER,
    CONTROL_STATUS_ERRORS,
    CONTROL_SUBMIT_CREDENTIALS,
    CONTROL_SUBMIT_INTENT,
    CONTROL_SUBMIT_RECEIPT,
    CONTROL_TIMEOUT,
    CONTROL_UNREGISTER,
    MEDIA_UPLOAD_CHUNK_BYTES,
)
from .errors import ControlRejected, ControlUnauthorized, ControlUnavailable
from .types.control import ServiceTokens, UnregisterInstance
from .types.dtos import MediaBatch

ResponseType = TypeVar("ResponseType", bound=BaseModel)


class ControlClient:
    """One service session per worker, separate from the provider's HTTP client.

    No automatic retries of exchange or refresh. A lost refresh reply discards
    the entire local session instead of replaying a possibly consumed token.
    """

    def __init__(
        self, *, http: BaseHTTPClient, service_id: UUID, bootstrap_secret: SecretStr
    ) -> None:
        self._http = http
        self._service_id = service_id
        self._bootstrap_secret = bootstrap_secret
        self._tokens: ServiceTokens | None = None
        self._access_until = 0.0
        self._refresh_until = 0.0
        self._lock = asyncio.Lock()

    @property
    def service_id(self) -> UUID:
        return self._service_id

    def _forget(self) -> None:
        self._tokens = None
        self._access_until = self._refresh_until = 0.0

    async def _request(
        self,
        *,
        path: str,
        payload: dict[str, object],
        response_type: type[ResponseType] | None,
        access: SecretStr | None = None,
    ) -> ResponseType | None:
        headers = {"Authorization": f"Bearer {access.get_secret_value()}"} if access else {}
        try:
            async with asyncio.timeout(CONTROL_TIMEOUT):
                response = await self._http.request("POST", path, json=payload, headers=headers)
        except (RequestError, TimeoutError):
            raise ControlUnavailable() from None
        except ResponseError as exc:
            raise CONTROL_STATUS_ERRORS.get(exc.status_code, ControlUnavailable)() from None
        if response_type is None:
            if response.status_code != 204:
                raise ControlUnavailable()
            return None
        try:
            return response_type.model_validate_json(response.content)
        except (ValidationError, ValueError):
            raise ControlUnavailable() from None

    def _install(self, tokens: ServiceTokens | None, *, started: float) -> SecretStr:
        if tokens is None:
            raise ControlUnavailable()
        access = tokens.access_token.get_secret_value()
        refresh = tokens.refresh_token.get_secret_value()
        if (
            not access.startswith("svc_")
            or not refresh.startswith("svr_")
            or started + tokens.expires_in <= monotonic()
        ):
            raise ControlUnavailable()
        self._tokens = tokens
        self._access_until = started + tokens.expires_in
        self._refresh_until = started + tokens.refresh_expires_in
        return tokens.access_token

    async def authenticate(self) -> None:
        async with self._lock:
            if self._tokens is not None:
                raise ControlUnauthorized()
            started = monotonic()
            tokens = await self._request(
                path=CONTROL_EXCHANGE,
                payload={
                    "service_id": str(self.service_id),
                    "bootstrap_secret": self._bootstrap_secret.get_secret_value(),
                },
                response_type=ServiceTokens,
            )
            self._install(tokens, started=started)

    async def _access(self) -> SecretStr:
        async with self._lock:
            tokens = self._tokens
            if tokens is None:
                raise ControlUnauthorized()
            if monotonic() + CONTROL_REFRESH_MARGIN < self._access_until:
                return tokens.access_token
            # Clear before the I/O: cancellation, timeout or malformed reply cannot
            # leave a token pair available for another refresh attempt.
            refresh_until = self._refresh_until
            self._forget()
            started = monotonic()
            if started >= refresh_until:
                raise ControlUnauthorized()
            rotated = await self._request(
                path=CONTROL_REFRESH,
                payload={"refresh_token": tokens.refresh_token.get_secret_value()},
                response_type=ServiceTokens,
            )
            return self._install(rotated, started=started)

    async def register(self, request: RegisterInstance) -> InstanceLease:
        lease = await self._request(
            path=CONTROL_REGISTER,
            payload=request.model_dump(mode="json"),
            response_type=InstanceLease,
            access=await self._access(),
        )
        if lease is None:
            raise ControlUnavailable()
        return lease

    async def heartbeat(self, request: InstanceHeartbeat) -> InstanceLease:
        lease = await self._request(
            path=CONTROL_HEARTBEAT,
            payload=request.model_dump(mode="json"),
            response_type=InstanceLease,
            access=await self._access(),
        )
        if lease is None:
            raise ControlUnavailable()
        return lease

    async def unregister(self, *, instance_id: UUID) -> None:
        await self._request(
            path=CONTROL_UNREGISTER,
            payload=UnregisterInstance(instance_id=instance_id).model_dump(mode="json"),
            response_type=None,
            access=await self._access(),
        )

    async def accept(self, *, command: SubmitCommand, instance_id: UUID) -> ClaimDisposition:
        result = await self._request(
            path=CONTROL_CLAIM,
            payload=ClaimRequest(instance_id=instance_id, command=command).model_dump(mode="json"),
            response_type=ClaimResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result.disposition

    async def begin_submit(self, request: SubmitIntentRequest) -> SubmitIntentResponse:
        # No automatic retry: loss of this reply is an ambiguous durable intent.
        result = await self._request(
            path=CONTROL_SUBMIT_INTENT,
            payload=request.model_dump(mode="json"),
            response_type=SubmitIntentResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def submit_credentials(
        self, request: SubmitCredentialRequest
    ) -> SubmitCredentialResponse:
        result = await self._request(
            path=CONTROL_SUBMIT_CREDENTIALS,
            payload=request.model_dump(mode="json"),
            response_type=SubmitCredentialResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def record_submission(self, request: SubmitReceiptRequest) -> SubmitReceiptResponse:
        result = await self._request(
            path=CONTROL_SUBMIT_RECEIPT,
            payload=request.model_dump(mode="json"),
            response_type=SubmitReceiptResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def claim_poll(self, request: PollClaimRequest) -> PollClaimResponse:
        result = await self._request(
            path=CONTROL_POLL_CLAIM,
            payload=request.model_dump(mode="json"),
            response_type=PollClaimResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def poll_credentials(self, request: SubmitCredentialRequest) -> SubmitCredentialResponse:
        result = await self._request(
            path=CONTROL_POLL_CREDENTIALS,
            payload=request.model_dump(mode="json"),
            response_type=SubmitCredentialResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def record_poll(self, request: PollReceiptRequest) -> PollReceiptResponse:
        result = await self._request(
            path=CONTROL_POLL_RECEIPT,
            payload=request.model_dump(mode="json"),
            response_type=PollReceiptResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def claim_media(self, request: MediaClaimRequest) -> MediaClaimResponse:
        result = await self._request(
            path=CONTROL_MEDIA_CLAIM,
            payload=request.model_dump(mode="json"),
            response_type=MediaClaimResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def media_credentials(self, request: SubmitCredentialRequest) -> SubmitCredentialResponse:
        result = await self._request(
            path=CONTROL_MEDIA_CREDENTIALS,
            payload=request.model_dump(mode="json"),
            response_type=SubmitCredentialResponse,
            access=await self._access(),
        )
        if result is None:
            raise ControlUnavailable()
        return result

    async def stage_media(self, batch: MediaBatch) -> MediaStageResponse:
        claim = batch.claim
        outputs = batch.outputs
        if not outputs or any(item.content_type != outputs[0].content_type for item in outputs):
            raise ControlRejected()
        lengths = tuple(len(item.data) for item in outputs)

        async def content() -> AsyncIterator[bytes]:
            for output in outputs:
                for offset in range(0, len(output.data), MEDIA_UPLOAD_CHUNK_BYTES):
                    yield output.data[offset : offset + MEDIA_UPLOAD_CHUNK_BYTES]

        access = await self._access()
        try:
            async with asyncio.timeout(CONTROL_MEDIA_STAGE_TIMEOUT):
                response = await self._http.request(
                    "POST",
                    CONTROL_MEDIA_STAGE,
                    params={
                        "generation_id": str(claim.generation_id),
                        "attempt_id": str(claim.attempt_id),
                        "instance_id": str(claim.instance_id),
                        "fence": str(claim.fence),
                    },
                    headers={
                        "Authorization": f"Bearer {access.get_secret_value()}",
                        "Content-Type": outputs[0].content_type,
                        "Content-Length": str(sum(lengths)),
                        "X-Media-Lengths": ",".join(map(str, lengths)),
                    },
                    content=content(),
                    follow_redirects=False,
                    timeout=CONTROL_MEDIA_STAGE_TIMEOUT,
                )
        except (RequestError, TimeoutError):
            raise ControlUnavailable() from None
        except ResponseError as exc:
            raise CONTROL_STATUS_ERRORS.get(exc.status_code, ControlUnavailable)() from None
        try:
            return MediaStageResponse.model_validate_json(response.content)
        except (ValidationError, ValueError):
            raise ControlUnavailable() from None

    async def forget(self) -> None:
        async with self._lock:
            self._forget()
