import asyncio
import signal

from ai_config.options import HTTPOptions
from ai_http.base import BaseHTTPClient
from ai_http.connection import HTTPConnection
from ai_provider_sdk.client import BaseProviderClient
from ai_provider_sdk.control import ControlClient
from ai_provider_sdk.factory import create_worker

from .adapter import MockAdapter
from .worker_config import MockWorkerConfig


async def run() -> None:
    config = MockWorkerConfig()  # type: ignore[call-arg]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed = []
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, stop.set)
            installed.append(signum)
        async with (
            HTTPConnection(options=HTTPOptions(base_url=config.control_url)).open() as control_http,
            HTTPConnection(
                options=HTTPOptions(base_url=config.mock_upstream_url)
            ).open() as upstream_http,
        ):
            control = ControlClient(
                http=BaseHTTPClient(client=control_http),
                service_id=config.worker_service_id,
                bootstrap_secret=config.worker_bootstrap_secret,
            )
            adapter = MockAdapter(
                client=BaseProviderClient(
                    http=BaseHTTPClient(client=upstream_http),
                )
            )
            worker = create_worker(
                control=control,
                adapter=adapter,
                adapter_version="1.0",
                broker_url=config.worker_broker_url,
                interval=config.worker_interval,
                error_interval=config.worker_error_interval,
            )
            await worker.run(stop=stop)
    finally:
        for signum in installed:
            loop.remove_signal_handler(signum)


def main() -> None:
    try:
        asyncio.run(run())
    except Exception as error:
        raise SystemExit(f"Mock worker stopped: {type(error).__name__}") from None
