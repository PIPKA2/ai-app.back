import asyncio
from time import monotonic
from uuid import UUID

from ai_types.dtos.v1.attempts import (
    SubmitCredentialRequest,
    SubmitIntentRequest,
    SubmitReceiptRequest,
)
from ai_types.dtos.v1.messages import SubmitCommand

from .constants import SUBMIT_EXECUTION_BUDGET, SUBMIT_UPSTREAM_TIMEOUT
from .errors import ControlUnavailable, ProviderOutcomeUnknown, WorkerLeaseLost
from .runtime import WorkerRuntime
from .types.dtos import CredentialContext, SubmitResult
from .types.protocols import ProviderAdapter, SubmitControl


class SubmitExecutor:
    """Execute an already claimed command. Never retry the upstream mutation.

    The caller must use the canonical command from durable handoff. This is not
    yet a registered consumer: reserved-claim recovery must be wired first.
    """

    def __init__(
        self, *, runtime: WorkerRuntime, control: SubmitControl, adapter: ProviderAdapter
    ) -> None:
        self._runtime = runtime
        self._control = control
        self._adapter = adapter

    def _require_ready(self, *, command: SubmitCommand, instance_id: UUID) -> None:
        self._runtime.require_ready()
        lease = self._runtime.lease
        if lease is None or lease.provider != command.provider or lease.instance_id != instance_id:
            raise WorkerLeaseLost()

    async def execute(self, *, command: SubmitCommand, instance_id: UUID) -> SubmitResult:
        self._require_ready(command=command, instance_id=instance_id)
        binding = SubmitIntentRequest(
            generation_id=command.generation_id,
            attempt_id=command.attempt_id,
            instance_id=instance_id,
            fence=command.fence,
        )
        started = monotonic()
        # Never retry intent: even a lost reply may have committed permission.
        permission = await self._control.begin_submit(binding)
        grant = await self._control.submit_credentials(
            SubmitCredentialRequest(
                attempt_id=binding.attempt_id, instance_id=instance_id, fence=binding.fence
            )
        )
        if grant.account_id != command.account_id or not grant.api_key.get_secret_value():
            raise ControlUnavailable()
        self._require_ready(command=command, instance_id=instance_id)
        remaining = SUBMIT_EXECUTION_BUDGET - (monotonic() - started)
        if remaining <= SUBMIT_UPSTREAM_TIMEOUT:
            raise WorkerLeaseLost()
        credential = CredentialContext(
            account_id=grant.account_id,
            credential_version=grant.credential_version,
            api_key=grant.api_key,
        )
        try:
            async with asyncio.timeout(SUBMIT_UPSTREAM_TIMEOUT):
                result = await self._adapter.submit(
                    command.payload, credential, permission.external_idempotency_key
                )
                result = SubmitResult.model_validate(result)
        except Exception:
            # Neither a timeout nor an arbitrary adapter exception proves that
            # the upstream did not accept the job. Recovery quarantines it.
            raise ProviderOutcomeUnknown() from None
        receipt = SubmitReceiptRequest(
            **binding.model_dump(), external_task_id=result.external_task_id
        )
        try:
            await self._control.record_submission(receipt)
        except ControlUnavailable:
            # Only the idempotent receipt can be retried, not the upstream call.
            if monotonic() - started >= SUBMIT_EXECUTION_BUDGET:
                raise
            await self._control.record_submission(receipt)
        return result
