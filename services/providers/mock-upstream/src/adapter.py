from importlib.resources import files
from uuid import UUID

from ai_provider_sdk.client import BaseProviderClient
from ai_provider_sdk.errors import ProviderRejected, ProviderUnauthorized
from ai_provider_sdk.types.dtos import (
    AccountResult,
    CredentialContext,
    DownloadedMedia,
    PollResult,
    SubmitResult,
)
from ai_types.dtos.v1.manifest import ProviderManifest
from ai_types.dtos.v1.messages import SubmitPayload
from ai_types.enums import HTTPMethod


class MockAdapter:
    def __init__(self, *, client: BaseProviderClient) -> None:
        self._client = client
        self._manifest = ProviderManifest.model_validate_json(
            files("mock_upstream").joinpath("manifest.json").read_text(),
        )

    @staticmethod
    def _headers(credential: CredentialContext) -> dict[str, str]:
        if credential.api_key is None:
            raise ProviderUnauthorized()
        return {
            "X-Mock-Account": str(credential.account_id),
            "X-Mock-Key": credential.api_key.get_secret_value(),
        }

    @staticmethod
    def _path(external_task_id: str) -> str:
        try:
            return f"/v1/jobs/{UUID(external_task_id)}"
        except ValueError:
            raise ProviderRejected() from None

    async def submit(
        self, request: SubmitPayload, credential: CredentialContext, idempotency_key: str
    ) -> SubmitResult:
        return await self._client.request(
            method=HTTPMethod.POST,
            path="/v1/jobs",
            response_type=SubmitResult,
            mutating=True,
            headers={**self._headers(credential), "Idempotency-Key": idempotency_key},
            json=request.model_dump(mode="json"),
        )

    async def poll(self, external_task_id: str, credential: CredentialContext) -> PollResult:
        return await self._client.request(
            method=HTTPMethod.GET,
            path=self._path(external_task_id),
            response_type=PollResult,
            headers=self._headers(credential),
        )

    async def cancel(self, external_task_id: str, credential: CredentialContext) -> PollResult:
        return await self._client.request(
            method=HTTPMethod.POST,
            path=self._path(external_task_id) + "/cancel",
            response_type=PollResult,
            mutating=True,
            headers=self._headers(credential),
        )

    async def check_account(self, credential: CredentialContext) -> AccountResult:
        return await self._client.request(
            method=HTTPMethod.GET,
            path="/v1/account",
            response_type=AccountResult,
            headers=self._headers(credential),
        )

    async def download_result(
        self,
        *,
        external_task_id: str,
        output_index: int,
        credential: CredentialContext,
        max_bytes: int,
    ) -> DownloadedMedia:
        if output_index != 0:
            raise ProviderRejected()
        data, content_type = await self._client.download_media(
            path=self._path(external_task_id) + "/result",
            headers=self._headers(credential),
            max_bytes=max_bytes,
        )
        if content_type == "image/png":
            return DownloadedMedia(data=data, content_type="image/png")
        if content_type == "video/mp4":
            return DownloadedMedia(data=data, content_type="video/mp4")
        raise ProviderRejected()

    def manifest(self) -> ProviderManifest:
        return self._manifest
