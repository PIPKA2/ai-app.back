"""Opt-in acceptance test against an already provisioned disposable mock stack."""

import hashlib
import os
import re
import secrets
import ssl
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import httpx


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def request(client, method, path, expected=200, **kwargs):
    response = client.request(method, path, **kwargs)
    require(
        response.status_code == expected,
        f"{method} {path}: expected {expected}, got {response.status_code}",
    )
    return response.json() if response.content else None


def login(client, email, password):
    tokens = request(client, "POST", "/v1/auth/login", json={"email": email, "password": password})
    client.headers["Authorization"] = "Bearer " + tokens["access_token"]


def register(client):
    email = f"mock-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(32)
    registered = request(
        client, "POST", "/v1/auth/register", 201, json={"email": email, "password": password}
    )
    login(client, email, password)
    return registered["id"]


def prepare_jobs(user):
    routes = request(user, "GET", "/v1/models")
    jobs = []
    for operation, mime in (("text-to-image", "image/png"), ("text-to-video", "video/mp4")):
        route = next(
            (
                r
                for r in routes
                if r["provider"] == "mock" and r["operation"] == operation and r["credits"] > 0
            ),
            None,
        )
        require(route is not None, f"No approved paid mock route for {operation}")
        body = {
            "model": route["model"],
            "operation": operation,
            "provider": "mock",
            "prompt": "Local acceptance fixture",
        }
        quote = request(user, "POST", "/v1/generations/quote", json=body)
        price = quote["credits"]
        require(type(price) is int and 0 < price <= 100000, "Unexpected mock price")
        jobs.append(
            (
                dict(body, price_rule_id=quote["price_rule_id"], credits=price),
                {"Idempotency-Key": uuid4().hex},
                price,
                mime,
            )
        )
    return jobs


def submit_job(user, job):
    payload, headers, price, mime = job
    # Both requests race on the same key. Exactly one job must be created.
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = [
            pool.submit(
                request, user, "POST", "/v1/generations", 202, json=payload, headers=headers
            )
            for _ in range(2)
        ]
        a, b = first.result(), second.result()
    require(a["id"] == b["id"], "Duplicate generation")
    require(a["quoted_price"] == price, "Unexpected quoted price")
    return a["id"], price, mime


def isolated_container(service, *, include_stopped=False):
    project = os.environ.get("COMPOSE_PROJECT_NAME", "")
    require(
        bool(re.fullmatch(r"ai-mock-[0-9a-f]{12}", project)),
        "Failure injection requires launcher-created disposable project",
    )
    result = subprocess.run(
        [
            "docker",
            "ps",
            *(["-a"] if include_stopped else []),
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            f"label=com.docker.compose.service={service}",
            "--format",
            "{{.ID}}",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    ids = result.stdout.splitlines()
    require(
        len(ids) == 1 and bool(re.fullmatch(r"[0-9a-f]{12,64}", ids[0])),
        "Expected exactly one isolated service container",
    )
    return ids[0]


def verify_analytics_outage(admin):
    container = isolated_container("clickhouse", include_stopped=True)
    state = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Running}}", container],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    require(state.stdout.strip() == "false", "ClickHouse must remain stopped")
    request(admin, "GET", "/health/ready")
    end = datetime.now(UTC) - timedelta(seconds=1)
    response = request(
        admin,
        "GET",
        "/admin/v1/analytics/generations",
        503,
        params={"start": (end - timedelta(days=1)).isoformat(), "end": end.isoformat()},
    )
    require(
        response["error"]["code"] == "ANALYTICS_UNAVAILABLE",
        "Expected isolated analytics error",
    )


def restart_confirmed_worker(user, jobs):
    # Only kill after both submissions have a durable upstream receipt.
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        states = [request(user, "GET", f"/v1/generations/{job[0]}")["status"] for job in jobs]
        if all(state in {"processing", "uploading", "completed"} for state in states):
            require("processing" in states, "Missed confirmed-processing failure window")
            break
        require(
            not set(states) & {"failed", "cancelled", "expired", "needs_reconciliation"},
            "Unexpected state before worker recovery",
        )
        time.sleep(0.25)
    else:
        raise RuntimeError("No confirmed submission before recovery deadline")
    container = isolated_container("mock-worker")
    for operation in (["kill", "--signal", "SIGKILL"], ["start"]):
        subprocess.run(
            ["docker", *operation, container],
            check=True,
            timeout=30,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    print("Injected worker crash after confirmed upstream acceptance", flush=True)


def verify_upstream_job_count(expected):
    container = isolated_container("mock-upstream")
    script = (
        "import sqlite3; "
        "db=sqlite3.connect('file:/var/lib/mock/jobs.sqlite3?mode=ro',uri=True); "
        "print(db.execute('SELECT count(*) FROM jobs').fetchone()[0]); db.close()"
    )
    result = subprocess.run(
        ["docker", "exec", container, "python", "-c", script],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    require(result.stdout.strip() == str(expected), "Duplicate upstream jobs")


def wait_jobs(user, jobs):
    pending = {job[0] for job in jobs}
    deadline = time.monotonic() + 300
    while pending and time.monotonic() < deadline:
        for generation in tuple(pending):
            current = request(user, "GET", f"/v1/generations/{generation}")
            if current["status"] == "completed":
                pending.remove(generation)
            else:
                require(
                    current["status"]
                    not in {"failed", "cancelled", "expired", "needs_reconciliation"},
                    "Mock generation reached unsuccessful state",
                )
        if pending:
            time.sleep(1)
    require(not pending, "Mock generation timed out")


def verify_asset(user, outsider, media, storage, generation, mime):
    assets = request(user, "GET", f"/v1/generations/{generation}/assets")["items"]
    require(len(assets) == 1, "Unexpected asset count")
    asset = assets[0]
    require(asset["content_type"] == mime, "Unexpected asset format")
    request(outsider, "GET", f"/v1/generations/{generation}", 404)
    request(outsider, "GET", f"/v1/generations/{generation}/assets", 404)
    request(outsider, "POST", f"/v1/assets/{asset['id']}/download", 404)
    signed = request(user, "POST", f"/v1/assets/{asset['id']}/download")
    url = signed["download_url"]
    parsed = urlsplit(url)
    require(
        (parsed.scheme, parsed.hostname, parsed.port)
        == (storage.scheme, storage.hostname, storage.port)
        and not parsed.username
        and not parsed.password
        and not parsed.fragment,
        "Untrusted signed download origin",
    )
    unsigned = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    with media.stream("GET", unsigned) as response:
        require(response.status_code in (401, 403), "Unsigned object access not denied")
    with media.stream("GET", url) as response:
        require(response.status_code == 200, "Asset download failed")
        digest = hashlib.sha256()
        size = 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            require(size <= 64 * 1024 * 1024, "Asset too large")
            digest.update(chunk)
    require(
        size == asset["byte_size"] and digest.hexdigest() == asset["sha256"],
        "Asset integrity mismatch",
    )


def run():
    require(
        os.environ.get("E2E_MOCK_CONFIRM") == "disposable",
        "Explicit disposable stack confirmation required",
    )
    base = os.environ.get("E2E_GATEWAY_URL", "http://127.0.0.1:8000")
    origin = urlsplit(base)
    require(
        origin.scheme == "http"
        and origin.hostname in ("127.0.0.1", "localhost")
        and not origin.username
        and not origin.password
        and not origin.query
        and not origin.fragment
        and origin.path in ("", "/"),
        "Expected local gateway origin",
    )
    storage = urlsplit(os.environ["E2E_STORAGE_ORIGIN"])
    require(
        storage.scheme == "https"
        and bool(storage.hostname)
        and not storage.username
        and not storage.password
        and not storage.query
        and not storage.fragment
        and storage.path in ("", "/"),
        "Expected trusted HTTPS storage origin",
    )
    ca_file = os.environ.get("E2E_STORAGE_CA_FILE")
    verify = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
    options = dict(base_url=base, timeout=15, trust_env=False, follow_redirects=False)
    with (
        httpx.Client(**options) as admin,
        httpx.Client(**options) as user,
        httpx.Client(**options) as outsider,
        httpx.Client(timeout=30, trust_env=False, follow_redirects=False, verify=verify) as media,
    ):
        login(admin, os.environ["E2E_ADMIN_EMAIL"], os.environ["E2E_ADMIN_PASSWORD"])
        analytics_outage = os.environ.get("E2E_CLICKHOUSE_STOPPED") == "1"
        if analytics_outage:
            verify_analytics_outage(admin)
        user_id = register(user)
        register(outsider)
        prepared = prepare_jobs(user)
        total = sum(job[2] for job in prepared)
        funding = total * 3
        request(
            admin,
            "POST",
            f"/admin/v1/users/{user_id}/adjustments",
            headers={"Idempotency-Key": uuid4().hex},
            json={"amount": funding, "reason": "Disposable mock acceptance"},
        )
        before = request(user, "GET", "/v1/me/balance")
        require(
            before["available_balance"] == funding and before["reserved_balance"] == 0,
            "Unexpected initial wallet",
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = list(pool.map(lambda job: submit_job(user, job), prepared))
        require(len({job[0] for job in jobs}) == len(jobs), "Distinct jobs unexpectedly merged")
        inject_failure = os.environ.get("E2E_MOCK_RESTART_WORKER") == "1"
        if inject_failure:
            restart_confirmed_worker(user, jobs)
        wait_jobs(user, jobs)
        if inject_failure:
            verify_upstream_job_count(len(jobs))
        for generation, _, mime in jobs:
            verify_asset(user, outsider, media, storage, generation, mime)
        history = request(user, "GET", "/v1/generations")["items"]
        require(
            {item["id"] for item in history} == {job[0] for job in jobs}
            and len(history) == len(jobs),
            "History mismatch",
        )
        final = request(user, "GET", "/v1/me/balance")
        require(
            final["available_balance"] == funding - total and final["reserved_balance"] == 0,
            "Final wallet mismatch",
        )
        ledger = request(user, "GET", "/v1/me/transactions")["items"]
        for generation, price, _ in jobs:
            entries = [row for row in ledger if row["generation_id"] == generation]
            require(
                sum(row["entry_type"] == "hold" for row in entries) == 1
                and sum(row["entry_type"] == "capture" for row in entries) == 1
                and sum(row["delta_available"] + row["delta_reserved"] for row in entries)
                == -price,
                "Ledger mismatch",
            )
        if analytics_outage:
            verify_analytics_outage(admin)
            print("PASS: paid generation and Gateway readiness during ClickHouse outage")
        print(
            "PASS: image and video jobs, concurrent replay, private assets, history, wallet and "
            "ledger"
        )


if __name__ == "__main__":
    try:
        run()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("Mock acceptance failed; inspect sanitized service logs") from None
