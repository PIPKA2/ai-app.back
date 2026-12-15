import asyncio
from time import monotonic

from ai_types.dtos.v1.attempts import SubmitCredentialRequest
from ai_types.dtos.v1.polling import PollClaimRequest, PollReceiptRequest
from ai_types.enums.polling import PollState

from .constants import POLL_EXECUTION_BUDGET, POLL_UPSTREAM_TIMEOUT
from .errors import ControlUnavailable, WorkerLeaseLost
from .runtime import WorkerRuntime
from .types.dtos import CredentialContext, PollResult
from .types.protocols import PollControl, ProviderAdapter


class PollExecutor:
    """One read-only check. A lost receipt is recovered by a new fenced claim.

    No loop or media transfer is started here; caller owns scheduling.
    """

    def __init__(
        self, *, runtime: WorkerRuntime, control: PollControl, adapter: ProviderAdapter
    ) -> None:
        self._runtime = runtime
        self._control = control
        self._adapter = adapter

    async def run_once(self) -> PollResult | None:
        self._runtime.require_ready()
        lease = self._runtime.lease
        if lease is None:
            raise WorkerLeaseLost()
        started = monotonic()
        async with asyncio.timeout(POLL_EXECUTION_BUDGET):
            response = await self._control.claim_poll(
                PollClaimRequest(instance_id=lease.instance_id)
            )
            claim = response.claim
            if claim is None:
                return None
            if claim.instance_id != lease.instance_id:
                raise ControlUnavailable()
            grant = await self._control.poll_credentials(
                SubmitCredentialRequest(
                    attempt_id=claim.attempt_id, instance_id=claim.instance_id, fence=claim.fence
                )
            )
            if grant.account_id != claim.account_id:
                raise ControlUnavailable()
            self._runtime.require_ready()
            current = self._runtime.lease
            if (
                current is None
                or current.instance_id != lease.instance_id
                or current.auth_version != lease.auth_version
            ):
                raise WorkerLeaseLost()
            if monotonic() - started + POLL_UPSTREAM_TIMEOUT >= POLL_EXECUTION_BUDGET:
                raise ControlUnavailable()
            async with asyncio.timeout(POLL_UPSTREAM_TIMEOUT):
                result = await self._adapter.poll(
                    claim.external_task_id,
                    CredentialContext(
                        account_id=grant.account_id,
                        credential_version=grant.credential_version,
                        api_key=grant.api_key,
                    ),
                )
            # Raw result references might contain signed URLs. Keep them local;
            # Stage 12 will re-read under media authorization and validate them.
            await self._control.record_poll(
                PollReceiptRequest(
                    generation_id=claim.generation_id,
                    attempt_id=claim.attempt_id,
                    instance_id=claim.instance_id,
                    fence=claim.fence,
                    state=PollState(result.state),
                    result_count=len(result.result_refs),
                )
            )
            return result
