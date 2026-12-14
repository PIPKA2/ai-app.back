from typing import Protocol

from pydantic import SecretStr

from .consumer import CommandConsumer
from .control import ControlClient
from .media import MediaExecutor
from .polling import PollExecutor
from .rabbit import create_command_broker
from .runtime import WorkerRuntime
from .submit import SubmitExecutor
from .supervisor import WorkerSupervisor
from .types.protocols import MediaProviderAdapter, ProviderAdapter


class WorkerAdapter(ProviderAdapter, MediaProviderAdapter, Protocol):
    """Adapter with both generation and bounded result acquisition support."""


def create_worker(
    *,
    control: ControlClient,
    adapter: WorkerAdapter,
    adapter_version: str,
    broker_url: SecretStr,
    interval: float = 1.0,
    error_interval: float = 5.0,
) -> WorkerSupervisor:
    manifest = adapter.manifest()
    runtime = WorkerRuntime(
        control=control, manifest=manifest, adapter_version=adapter_version,
    )
    consumer = CommandConsumer(
        provider=manifest.provider,
        runtime=runtime,
        handler=control,
        executor=SubmitExecutor(runtime=runtime, control=control, adapter=adapter),
    )
    broker = create_command_broker(url=broker_url, consumer=consumer)
    return WorkerSupervisor(
        runtime=runtime,
        polling=PollExecutor(runtime=runtime, control=control, adapter=adapter),
        media=MediaExecutor(runtime=runtime, control=control, adapter=adapter),
        broker=broker,
        interval=interval,
        error_interval=error_interval,
    )
