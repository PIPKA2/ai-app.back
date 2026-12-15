"""Provision analytics-only broker access and quarantine without redeclaring the live queue."""

import os
from urllib.parse import quote, urlsplit

import httpx

from .rabbitmq_topology import ANALYTICS, DEAD, DENY, EVENTS, exact

QUARANTINE = ANALYTICS + ".dead"
POLICY = "ai-analytics-quarantine-v1"


def provision(
    client: httpx.Client, *, vhost: str, consumer: str, administrator: str
) -> None:
    if not consumer or consumer == administrator or not vhost:
        raise ValueError("A dedicated analytics identity is required")
    v = quote(vhost, safe="")
    user = client.get(f"/api/users/{quote(consumer, safe='')}")
    user.raise_for_status()
    if user.json().get("tags"):
        raise ValueError("Analytics identity must not have management tags")
    queue = client.get(f"/api/queues/{v}/{ANALYTICS}")
    queue.raise_for_status()
    if queue.json().get("type") != "quorum":
        raise ValueError("Analytics queue must already be provisioned as quorum")

    client.put(
        f"/api/queues/{v}/{QUARANTINE}",
        json={"durable": True, "auto_delete": False, "arguments": {"x-queue-type": "quorum"}},
    ).raise_for_status()
    client.post(
        f"/api/bindings/{v}/e/{DEAD}/q/{QUARANTINE}",
        json={"routing_key": ANALYTICS, "arguments": {}},
    ).raise_for_status()
    client.post(
        f"/api/bindings/{v}/e/{EVENTS}/q/{ANALYTICS}",
        json={"routing_key": "billing.#", "arguments": {}},
    ).raise_for_status()
    client.post(
        f"/api/bindings/{v}/e/{EVENTS}/q/{ANALYTICS}",
        json={"routing_key": "provider.#", "arguments": {}},
    ).raise_for_status()
    policy = {
        "pattern": exact(ANALYTICS),
        "definition": {
            "dead-letter-exchange": DEAD,
            "dead-letter-routing-key": ANALYTICS,
            "dead-letter-strategy": "at-least-once",
            "overflow": "reject-publish",
        },
        "priority": 50,
        "apply-to": "quorum_queues",
    }
    client.put(f"/api/policies/{v}/{POLICY}", json=policy).raise_for_status()
    client.put(
        f"/api/permissions/{v}/{quote(consumer, safe='')}",
        json={"configure": DENY, "write": DENY, "read": exact(ANALYTICS)},
    ).raise_for_status()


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
        administrator = os.environ["RABBITMQ_MANAGEMENT_USER"]
        with httpx.Client(
            base_url=origin,
            auth=(administrator, os.environ["RABBITMQ_MANAGEMENT_PASSWORD"]),
            timeout=10,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            provision(
                client,
                vhost=os.environ.get("RABBITMQ_VHOST", "/"),
                consumer=os.environ["ANALYTICS_RABBITMQ_USER"],
                administrator=administrator,
            )
    except Exception:
        raise SystemExit("Analytics broker provisioning failed") from None
    print("Analytics queue quarantine and scoped consumer permissions provisioned")


if __name__ == "__main__":
    main()
