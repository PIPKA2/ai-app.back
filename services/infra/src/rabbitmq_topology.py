import os
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

COMMANDS = "generation.commands.v1"
EVENTS = "generation.events.v1"
DEAD = "generation.dead.v1"
ANALYTICS = "generation.analytics.v1"
DENY = r"(?!)"
Operation = tuple[str, str, dict[str, Any]]


def exact(*names: str) -> str:
    return "^(" + "|".join(re.escape(name) for name in names) + ")$"


def topology(provider: str, vhost: str, publisher: str, worker: str) -> list[Operation]:
    if provider == "analytics" or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", provider):
        raise ValueError("Invalid provider")
    if not publisher or not worker or publisher == worker or not vhost:
        raise ValueError("Distinct runtime identities and vhost required")
    queue = f"generation.{provider}.v1"
    dead_queue = queue + ".dead"
    v = quote(vhost, safe="")

    def exchange(name: str, kind: str) -> Operation:
        return (
            "PUT",
            f"/api/exchanges/{v}/{name}",
            {
                "type": kind,
                "durable": True,
                "auto_delete": False,
                "internal": False,
                "arguments": {},
            },
        )

    def declare(name: str, arguments: dict[str, Any]) -> Operation:
        return (
            "PUT",
            f"/api/queues/{v}/{name}",
            {
                "durable": True,
                "auto_delete": False,
                "arguments": arguments,
            },
        )

    def bind(source: str, destination: str, key: str) -> Operation:
        return (
            "POST",
            f"/api/bindings/{v}/e/{source}/q/{destination}",
            {
                "routing_key": key,
                "arguments": {},
            },
        )

    def permissions(user: str, configure: str, write: str, read: str) -> Operation:
        return (
            "PUT",
            f"/api/permissions/{v}/{quote(user, safe='')}",
            {
                "configure": configure,
                "write": write,
                "read": read,
            },
        )

    return [
        exchange(COMMANDS, "direct"),
        exchange(EVENTS, "topic"),
        exchange(DEAD, "direct"),
        declare(dead_queue, {"x-queue-type": "quorum"}),
        bind(DEAD, dead_queue, queue),
        declare(
            queue,
            {
                "x-queue-type": "quorum",
                "x-delivery-limit": 5,
                "x-dead-letter-exchange": DEAD,
                "x-dead-letter-routing-key": queue,
                "x-dead-letter-strategy": "at-least-once",
                "x-overflow": "reject-publish",
            },
        ),
        bind(COMMANDS, queue, queue),
        declare(ANALYTICS, {"x-queue-type": "quorum"}),
        bind(EVENTS, ANALYTICS, "generation.#"),
        bind(EVENTS, ANALYTICS, "billing.#"),
        bind(EVENTS, ANALYTICS, "provider.#"),
        permissions(publisher, DENY, exact(COMMANDS, EVENTS), DENY),
        # The FastStream direct-reply consumer may require the special
        # reply-to pseudo-queue. Never allow arbitrary queue declarations.
        permissions(
            worker, exact("amq.rabbitmq.reply-to"), DENY, exact(queue, "amq.rabbitmq.reply-to")
        ),
    ]


def provision(
    client: httpx.Client,
    *,
    provider: str,
    vhost: str,
    publisher: str,
    worker: str,
    administrator: str,
) -> None:
    if administrator in (publisher, worker):
        raise ValueError("Runtime identities must not be administrators")
    operations = topology(provider, vhost, publisher, worker)
    # Users are operator-created; never rotate or overwrite passwords here.
    for user in (publisher, worker):
        response = client.get(f"/api/users/{quote(user, safe='')}")
        response.raise_for_status()
        if response.json().get("tags"):
            raise ValueError("Runtime identity must not have management tags")
    for method, path, body in operations:
        client.request(method, path, json=body).raise_for_status()


def create_missing_runtime_users(
    client: httpx.Client,
    *,
    administrator: str,
    publisher: str,
    worker: str,
    publisher_password: str,
    worker_password: str,
) -> None:
    """Fresh disposable stacks only. Never replace existing passwords."""
    if (
        len({administrator, publisher, worker}) != 3
        or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) for name in (publisher, worker))
        or any(len(value) < 32 for value in (publisher_password, worker_password))
        or publisher_password == worker_password
    ):
        raise ValueError("Invalid runtime identity configuration")
    for name, password in ((publisher, publisher_password), (worker, worker_password)):
        path = f"/api/users/{quote(name, safe='')}"
        response = client.get(path)
        if response.status_code != 404:
            response.raise_for_status()
            raise ValueError("Runtime identity already exists; refusing to replace it")
        client.put(path, json={"password": password, "tags": ""}).raise_for_status()


def main() -> None:
    try:
        origin = os.environ["RABBITMQ_MANAGEMENT_URL"]
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise ValueError("Invalid management origin")
        admin = os.environ["RABBITMQ_MANAGEMENT_USER"]
        with httpx.Client(
            base_url=origin,
            auth=(admin, os.environ["RABBITMQ_MANAGEMENT_PASSWORD"]),
            timeout=10,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            if os.environ.get("RABBITMQ_CREATE_RUNTIME_USERS") == "disposable":
                create_missing_runtime_users(
                    client,
                    administrator=admin,
                    publisher=os.environ["RUNTIME_RABBITMQ_USER"],
                    worker=os.environ["PROVIDER_RABBITMQ_USER"],
                    publisher_password=os.environ["RUNTIME_RABBITMQ_PASSWORD"],
                    worker_password=os.environ["PROVIDER_RABBITMQ_PASSWORD"],
                )
            provision(
                client,
                provider=os.environ["RABBITMQ_PROVIDER"],
                vhost=os.environ.get("RABBITMQ_VHOST", "/"),
                publisher=os.environ["RUNTIME_RABBITMQ_USER"],
                worker=os.environ["PROVIDER_RABBITMQ_USER"],
                administrator=admin,
            )
    except Exception:
        raise SystemExit("RabbitMQ provisioning failed; inspect topology and permissions") from None
    print("RabbitMQ topology and permissions provisioned")
