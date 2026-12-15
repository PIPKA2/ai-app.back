"""Opt-in acceptance test against an already provisioned disposable mock stack."""
import hashlib
import os
import secrets
import ssl
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def request(client, method, path, expected=200, **kwargs):
    response = client.request(method, path, **kwargs)
    require(response.status_code == expected,
            f"{method} {path}: expected {expected}, got {response.status_code}")
    return response.json() if response.content else None


def login(client, email, password):
    tokens = request(client, "POST", "/v1/auth/login",
                     json={"email": email, "password": password})
    client.headers["Authorization"] = "Bearer " + tokens["access_token"]


def run():
    require(os.environ.get("E2E_MOCK_CONFIRM") == "disposable",
            "Explicit disposable stack confirmation required")
    base = os.environ.get("E2E_GATEWAY_URL", "http://127.0.0.1:8000")
    origin = urlsplit(base)
    require(origin.scheme == "http" and origin.hostname in ("127.0.0.1", "localhost")
            and not origin.username and not origin.password and not origin.query
            and not origin.fragment and origin.path in ("", "/"),
            "Expected local gateway origin")
    storage = urlsplit(os.environ["E2E_STORAGE_ORIGIN"])
    require(storage.scheme == "https" and bool(storage.hostname)
            and not storage.username and not storage.password and not storage.query
            and not storage.fragment and storage.path in ("", "/"),
            "Expected trusted HTTPS storage origin")
    run_id = uuid4().hex
    options = dict(base_url=base, timeout=15, trust_env=False, follow_redirects=False)
    with httpx.Client(**options) as admin, httpx.Client(**options) as user:
        login(admin, os.environ["E2E_ADMIN_EMAIL"], os.environ["E2E_ADMIN_PASSWORD"])
        email = f"mock-{run_id}@example.com"
        password = secrets.token_urlsafe(32)
        registered = request(user, "POST", "/v1/auth/register", 201,
                             json={"email": email, "password": password})
        login(user, email, password)
        routes = request(user, "GET", "/v1/models")
        route = next((r for r in routes if r["provider"] == "mock"
                      and r["operation"] == "text-to-image" and r["credits"] > 0), None)
        require(route is not None, "No approved paid mock image route")
        body = {"model": route["model"], "operation": route["operation"],
                "provider": "mock", "prompt": "Local acceptance fixture"}
        quote = request(user, "POST", "/v1/generations/quote", json=body)
        price = quote["credits"]
        require(type(price) is int and 0 < price <= 100000, "Unexpected mock price")
        funding = price * 3
        request(admin, "POST", f"/admin/v1/users/{registered['id']}/adjustments",
                headers={"Idempotency-Key": run_id + "-fund"},
                json={"amount": funding, "reason": "Disposable mock acceptance"})
        before = request(user, "GET", "/v1/me/balance")
        require(before["available_balance"] == funding and before["reserved_balance"] == 0,
                "Unexpected initial wallet")
        payload = dict(body, price_rule_id=quote["price_rule_id"], credits=price)
        headers = {"Idempotency-Key": run_id}
        job = request(user, "POST", "/v1/generations", 202, json=payload, headers=headers)
        repeat = request(user, "POST", "/v1/generations", 202, json=payload, headers=headers)
        require(job["id"] == repeat["id"], "Duplicate generation")
        generation = job["id"]
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            current = request(user, "GET", f"/v1/generations/{generation}")
            if current["status"] == "completed":
                break
            require(current["status"] not in {"failed", "cancelled", "expired", "needs_reconciliation"},
                    "Mock generation reached unsuccessful state")
            time.sleep(1)
        else:
            raise RuntimeError("Mock generation timed out")
        assets = request(user, "GET", f"/v1/generations/{generation}/assets")["items"]
        require(len(assets) == 1, "Unexpected asset count")
        asset = assets[0]
        require(asset["content_type"] == "image/png", "Unexpected asset format")
        signed = request(user, "POST", f"/v1/assets/{asset['id']}/download")
        url = signed["download_url"]
        parsed = urlsplit(url)
        require((parsed.scheme, parsed.hostname, parsed.port) ==
                (storage.scheme, storage.hostname, storage.port)
                and not parsed.username and not parsed.password and not parsed.fragment,
                "Untrusted signed download origin")
        ca_file = os.environ.get("E2E_STORAGE_CA_FILE")
        verify = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
        with httpx.Client(timeout=30, trust_env=False, follow_redirects=False, verify=verify) as media:
            with media.stream("GET", url) as response:
                require(response.status_code == 200, "Asset download failed")
                digest = hashlib.sha256()
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    require(size <= 64 * 1024 * 1024, "Asset too large")
                    digest.update(chunk)
        require(size == asset["byte_size"] and digest.hexdigest() == asset["sha256"],
                "Asset integrity mismatch")
        history = request(user, "GET", "/v1/generations")["items"]
        require(sum(item["id"] == generation for item in history) == 1, "History mismatch")
        final = request(user, "GET", "/v1/me/balance")
        require(final["available_balance"] == funding - price and final["reserved_balance"] == 0,
                "Final wallet mismatch")
        ledger = request(user, "GET", "/v1/me/transactions")["items"]
        entries = [row for row in ledger if row["generation_id"] == generation]
        require(sum(row["entry_type"] == "hold" for row in entries) == 1
                and sum(row["entry_type"] == "capture" for row in entries) == 1
                and sum(row["delta_available"] + row["delta_reserved"] for row in entries) == -price,
                "Ledger mismatch")
        print("PASS: mock generation, replay, asset integrity, history, wallet and ledger")


if __name__ == "__main__":
    try:
        run()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("Mock acceptance failed; inspect sanitized service logs") from None
