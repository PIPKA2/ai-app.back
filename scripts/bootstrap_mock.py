"""One-shot bootstrap for a fresh disposable stack; no credential files."""

import os
import subprocess
import time

import httpx
from e2e_mock import login, request, require


def run():
    require(
        os.environ.get("E2E_MOCK_CONFIRM") == "disposable",
        "Explicit disposable stack confirmation required",
    )
    key = os.environ["MOCK_API_KEY"]
    require(bool(key), "Mock API key required")
    require(bool(os.environ.get("WORKER_BROKER_URL")), "Scoped worker broker URL required")
    with httpx.Client(
        base_url="http://127.0.0.1:8000", timeout=15, trust_env=False, follow_redirects=False
    ) as admin:
        login(admin, os.environ["E2E_ADMIN_EMAIL"], os.environ["E2E_ADMIN_PASSWORD"])
        provider = request(
            admin,
            "POST",
            "/admin/v1/catalog/provider",
            201,
            json={"slug": "mock", "display_name": "Mock"},
        )
        pid = provider["id"]
        request(admin, "PATCH", f"/admin/v1/catalog/provider/{pid}", json={"enabled": True})
        request(
            admin,
            "PUT",
            f"/admin/v1/catalog/providers/{pid}/dispatch-limits",
            204,
            json={"max_active_tasks": 2},
        )
        service = request(
            admin,
            "POST",
            "/admin/v1/providers/mock/services",
            201,
            json={"name": "mock-local-worker"},
        )
        account = request(
            admin,
            "POST",
            "/admin/v1/providers/mock/accounts",
            201,
            json={
                "label": "Disposable mock account",
                "max_concurrent_tasks": 2,
                "credential": {"auth_type": "api_key", "api_key": key},
            },
        )
        env = dict(
            os.environ,
            WORKER_SERVICE_ID=service["service_id"],
            WORKER_BOOTSTRAP_SECRET=service["bootstrap_secret"],
        )
        subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                "/dev/null",
                "-f",
                "docker-compose.yaml",
                "-f",
                "docker-compose.mock.yaml",
                "--profile",
                "pipeline",
                "up",
                "-d",
                "--build",
                "mock-worker",
                "mock-health",
            ],
            env=env,
            check=True,
        )
        path = f"/admin/v1/catalog/providers/{pid}/manifests/2"
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            response = admin.get(path)
            if response.status_code == 200:
                manifest = response.json()
                break
            require(response.status_code == 404, "Manifest lookup failed")
            time.sleep(1)
        else:
            raise RuntimeError("Mock worker manifest not registered")
        require(
            manifest["provider"] == "mock" and manifest["manifest_version"] == 2,
            "Unexpected manifest",
        )
        for operation in ("text-to-image", "text-to-video"):
            external = "mock-" + operation
            require(
                any(
                    m["external_model_id"] == external and m["operation"] == operation
                    for m in manifest["models"]
                ),
                "Expected mock capability missing",
            )
            model = request(
                admin,
                "POST",
                "/admin/v1/catalog/model",
                201,
                json={"slug": external, "display_name": external},
            )
            mid = model["id"]
            route = request(
                admin,
                "POST",
                "/admin/v1/catalog/routes/approve",
                201,
                json={
                    "provider_id": pid,
                    "model_id": mid,
                    "manifest_version": 2,
                    "external_model_id": external,
                    "operation": operation,
                },
            )
            rid = route["id"]
            request(
                admin,
                "POST",
                f"/admin/v1/catalog/models/{mid}/prices",
                json={"operation": operation, "credits": 10},
            )
            request(
                admin,
                "PUT",
                f"/admin/v1/provider-accounts/{account['id']}/models/{rid}",
                204,
                json={"enabled": True},
            )
            request(
                admin,
                "PUT",
                f"/admin/v1/catalog/routes/{rid}/dispatch-cost",
                204,
                json={"estimated_cost": "1.00000000", "cost_unit": "MOCK_CREDIT"},
            )
            request(admin, "PATCH", f"/admin/v1/catalog/model/{mid}", json={"enabled": True})
            request(admin, "PATCH", f"/admin/v1/catalog/route/{rid}", json={"enabled": True})
            print(f"Prepared enabled route: {rid}; model: {mid}; provider: {pid}")
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            accounts = request(admin, "GET", "/admin/v1/providers/mock/accounts")["items"]
            current = next((item for item in accounts if item["id"] == account["id"]), None)
            if (
                current
                and current["status"] == "active"
                and current["balance_unit"] == "MOCK_CREDIT"
            ):
                break
            time.sleep(2)
        else:
            raise RuntimeError("Mock account did not become active")
        subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                "/dev/null",
                "-f",
                "docker-compose.yaml",
                "-f",
                "docker-compose.mock.yaml",
                "--profile",
                "pipeline",
                "up",
                "-d",
                "--build",
                "control-runtime",
            ],
            env=env,
            check=True,
        )
        print("Mock catalog, dispatch policies and worker prepared; run make e2e-mock.")


if __name__ == "__main__":
    try:
        run()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit(
            "Mock bootstrap failed; inspect sanitized logs; do not blindly retry"
        ) from None
