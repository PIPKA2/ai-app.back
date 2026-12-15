import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic
from uuid import uuid4

from ai_types.dtos.v1.manifest import ProviderManifest
from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease, RegisterInstance

from .constants import WORKER_HEARTBEAT_INTERVAL, WORKER_LEASE_MARGIN, WORKER_LEASE_TTL
from .control import ControlClient
from .errors import ControlError, WorkerLeaseLost


class WorkerRuntime:
    """Registry lifecycle only; the consumer must gate claims on require_ready().

    One runtime is one process incarnation. It never re-registers a lost lease.
    Already claimed work requires a separate durable attempt-fence protocol.
    """

    def __init__(
        self, *, control: ControlClient, manifest: ProviderManifest, adapter_version: str
    ) -> None:
        self._control = control
        self._registration = RegisterInstance(
            instance_id=uuid4(), adapter_version=adapter_version, manifest=manifest, ready=False
        )
        self._lease: InstanceLease | None = None
        self._deadline = 0.0
        self._lost = asyncio.Event()
        self._lock = asyncio.Lock()
        self._started = False
        self._accepting = False
        self._draining = False

    @property
    def ready(self) -> bool:
        return (
            self._accepting
            and not self._lost.is_set()
            and not self._draining
            and self._lease is not None
            and monotonic() < self._deadline
        )

    @property
    def lease(self) -> InstanceLease | None:
        return self._lease

    def require_ready(self) -> None:
        if not self.ready:
            raise WorkerLeaseLost()

    async def wait_lost(self) -> None:
        await self._lost.wait()

    def _fail(self) -> None:
        self._accepting = False
        self._lost.set()

    def _accept(self, lease: InstanceLease, *, started: float, ready: bool, draining: bool) -> None:
        registration = self._registration
        previous = self._lease
        if (
            lease.instance_id != registration.instance_id
            or lease.service_id != self._control.service_id
            or lease.provider != registration.manifest.provider
            or lease.adapter_version != registration.adapter_version
            or lease.manifest_version != registration.manifest.manifest_version
            or lease.ready != ready
            or lease.draining != draining
            or (
                previous is not None
                and (
                    lease.manifest_digest != previous.manifest_digest
                    or lease.auth_version != previous.auth_version
                )
            )
        ):
            self._fail()
            raise WorkerLeaseLost()
        # Use the request start, never the response time, as a conservative bound.
        self._deadline = started + WORKER_LEASE_TTL - WORKER_LEASE_MARGIN
        if monotonic() >= self._deadline:
            self._fail()
            raise WorkerLeaseLost()
        self._lease = lease
        self._accepting = ready

    async def _heartbeat(self, *, ready: bool, draining: bool) -> None:
        if self._lost.is_set() or self._lease is None or monotonic() >= self._deadline:
            self._fail()
            raise WorkerLeaseLost()
        started = monotonic()
        try:
            lease = await self._control.heartbeat(
                InstanceHeartbeat(
                    instance_id=self._registration.instance_id,
                    ready=ready,
                    draining=draining,
                )
            )
            self._accept(lease, started=started, ready=ready, draining=draining)
        except BaseException:
            # Includes cancellation during an in-flight heartbeat: outcome unknown.
            self._fail()
            raise

    async def set_ready(self, ready: bool) -> None:
        async with self._lock:
            if self._draining:
                raise WorkerLeaseLost()
            if not ready:
                self._accepting = False
            await self._heartbeat(ready=ready, draining=False)

    async def begin_drain(self) -> None:
        async with self._lock:
            self._accepting = False
            if self._draining:
                return
            self._draining = True
            await self._heartbeat(ready=False, draining=True)

    async def _loop(self) -> None:
        while not self._lost.is_set():
            await asyncio.sleep(WORKER_HEARTBEAT_INTERVAL)
            async with self._lock:
                try:
                    await self._heartbeat(ready=self._accepting, draining=self._draining)
                except Exception:
                    # An unexpected transport/adapter error also closes readiness.
                    self._fail()
                    return

    @asynccontextmanager
    async def open(self) -> AsyncIterator["WorkerRuntime"]:
        if self._started:
            raise WorkerLeaseLost()
        self._started = True
        task: asyncio.Task[None] | None = None
        registered = False
        try:
            await self._control.authenticate()
            started = monotonic()
            # On ambiguous registration, cleanup can still use our unique instance ID.
            registered = True
            lease = await self._control.register(self._registration)
            self._accept(lease, started=started, ready=False, draining=False)
            task = asyncio.create_task(self._loop())
            yield self
        finally:
            self._fail()
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            try:
                if registered:
                    await self._control.unregister(instance_id=self._registration.instance_id)
            except ControlError:
                # If Control is down, the Redis TTL remains the upper bound.
                pass
            finally:
                await self._control.forget()
