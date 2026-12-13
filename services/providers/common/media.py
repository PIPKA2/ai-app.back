import asyncio

from ai_types.dtos.v1.attempts import SubmitCredentialRequest
from ai_types.dtos.v1.media import MediaClaimRequest
from ai_types.dtos.v1.registry import InstanceLease

from .constants import MEDIA_EXECUTION_BUDGET, MEDIA_MAX_BYTES, POLL_UPSTREAM_TIMEOUT
from .errors import ControlUnavailable, ProviderRejected, WorkerLeaseLost
from .runtime import WorkerRuntime
from .types.dtos import CredentialContext, DownloadedMedia, MediaBatch
from .types.protocols import MediaControl, MediaProviderAdapter


class MediaExecutor:
    """Read-only acquisition. Does not create assets, upload or settle money."""

    def __init__(self, *, runtime: WorkerRuntime, control: MediaControl,
                 adapter: MediaProviderAdapter) -> None:
        self._runtime = runtime
        self._control = control
        self._adapter = adapter

    def _require_binding(self, *, lease: InstanceLease) -> None:
        self._runtime.require_ready()
        current = self._runtime.lease
        if current is None or current != lease:
            raise WorkerLeaseLost()

    async def run_once(self) -> MediaBatch | None:
        self._runtime.require_ready()
        lease = self._runtime.lease
        if lease is None:
            raise WorkerLeaseLost()
        async with asyncio.timeout(MEDIA_EXECUTION_BUDGET):
            response = await self._control.claim_media(MediaClaimRequest(instance_id=lease.instance_id))
            claim = response.claim
            if claim is None:
                return None
            if claim.instance_id != lease.instance_id:
                raise ControlUnavailable()
            self._require_binding(lease=lease)
            grant = await self._control.media_credentials(SubmitCredentialRequest(
                attempt_id=claim.attempt_id, instance_id=claim.instance_id, fence=claim.fence))
            if grant.account_id != claim.account_id:
                raise ControlUnavailable()
            credential = CredentialContext(account_id=grant.account_id,
                credential_version=grant.credential_version, api_key=grant.api_key)
            self._require_binding(lease=lease)
            async with asyncio.timeout(POLL_UPSTREAM_TIMEOUT):
                observation = await self._adapter.poll(claim.external_task_id, credential)
            # Never follow arbitrary result_refs. Only the adapter's trusted path
            # builder may resolve an output index against the external task ID.
            if observation.state != 'succeeded' or len(observation.result_refs) != claim.result_count:
                raise ProviderRejected()
            remaining = MEDIA_MAX_BYTES
            outputs: list[DownloadedMedia] = []
            for index in range(claim.result_count):
                self._require_binding(lease=lease)
                if remaining <= 0:
                    raise ProviderRejected()
                output = await self._adapter.download_result(external_task_id=claim.external_task_id,
                    output_index=index, credential=credential, max_bytes=remaining)
                if len(output.data) > remaining:
                    raise ProviderRejected()
                remaining -= len(output.data)
                outputs.append(output)
            self._require_binding(lease=lease)
            return MediaBatch(claim=claim, outputs=tuple(outputs))
