"""Run acceptance on a unique disposable Compose project, never the normal stack."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import httpx
from e2e_mock import login, request, require

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    "/dev/null",
    "-f",
    "docker-compose.yaml",
    "-f",
    "docker-compose.mock.yaml",
    "-f",
    "docker-compose.acceptance.yaml",
    "--profile",
    "pipeline",
    "--profile",
    "migration",
]
BASE_SECRETS = (
    "POSTGRES_BOOTSTRAP_PASSWORD",
    "POSTGRES_CORE_PASSWORD",
    "POSTGRES_MIGRATION_PASSWORD",
    "REDIS_AUTH_PASSWORD",
    "REDIS_RUNTIME_PASSWORD",
    "RABBITMQ_PASSWORD",
    "CLICKHOUSE_PASSWORD",
    "S3_SECRET_KEY",
)


def command(args, env, *, timeout=600, data=None):
    subprocess.run(
        args,
        cwd=ROOT,
        env=env,
        input=data,
        text=True,
        check=True,
        timeout=timeout,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def generate_tls(directory, env):
    # Temporary TLS key files only; no provider credentials or tokens on disk.
    path = Path(directory)
    ext = path / "extensions.cnf"
    ext.write_text(
        "subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n"
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
    )
    command(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=Disposable Mock CA",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-keyout",
            str(path / "ca.key"),
            "-out",
            str(path / "ca.crt"),
        ],
        env,
    )
    command(
        [
            "openssl",
            "req",
            "-new",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            "/CN=127.0.0.1",
            "-keyout",
            str(path / "server.key"),
            "-out",
            str(path / "server.csr"),
        ],
        env,
    )
    command(
        [
            "openssl",
            "x509",
            "-req",
            "-in",
            str(path / "server.csr"),
            "-CA",
            str(path / "ca.crt"),
            "-CAkey",
            str(path / "ca.key"),
            "-CAcreateserial",
            "-days",
            "1",
            "-sha256",
            "-extfile",
            str(ext),
            "-out",
            str(path / "server.crt"),
        ],
        env,
    )
    # Only leaf key/cert needed by the proxy; CA signing key is not mounted.
    (path / "ca.key").unlink()
    (path / "server.key").chmod(0o600)


def prepare_admin(env):
    with httpx.Client(
        base_url="http://127.0.0.1:8000", timeout=15, trust_env=False, follow_redirects=False
    ) as client:
        registered = request(
            client,
            "POST",
            "/v1/auth/register",
            201,
            json={"email": env["E2E_ADMIN_EMAIL"], "password": env["E2E_ADMIN_PASSWORD"]},
        )
    uid = UUID(registered["id"])
    audit_id = uuid4()
    # Only executed as bootstrap_admin on our new disposable DB. Never expose
    # a public privilege-elevation endpoint; normal registration creates wallet.
    sql = f"""BEGIN;
LOCK TABLE identity.user_accounts IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM identity.user_accounts WHERE role = 'admin') THEN
        RAISE EXCEPTION 'Administrator already exists';
    END IF;
    UPDATE identity.user_accounts SET role = 'admin', auth_version = auth_version + 1
    WHERE id = '{uid}' AND role = 'user' AND status = 'active';
    IF NOT FOUND THEN RAISE EXCEPTION 'Missing disposable user'; END IF;
END $$;
INSERT INTO security.audit_log (id, actor_type, actor_id, action, resource_type, resource_id)
VALUES ('{audit_id}', 'system', 'disposable-bootstrap', 'identity.bootstrap_admin', 'user',
    '{uid}');
COMMIT;
"""
    command(
        COMPOSE
        + [
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "bootstrap_admin",
            "-d",
            "ai_app",
            "-v",
            "ON_ERROR_STOP=1",
        ],
        env,
        data=sql,
    )


def configuration(project, directory):
    env = dict(os.environ)
    for name in BASE_SECRETS:
        env[name] = secrets.token_urlsafe(32)
    env.update(
        COMPOSE_PROJECT_NAME=project,
        GENERATION_NETWORK_NAME=project + "-generation",
        MOCK_TLS_DIR=directory,
        E2E_STORAGE_CA_FILE=str(Path(directory) / "ca.crt"),
        E2E_GATEWAY_URL="http://127.0.0.1:8000",
        E2E_STORAGE_ORIGIN="https://127.0.0.1:9443",
        E2E_ADMIN_EMAIL=f"{project}@example.com",
        E2E_ADMIN_PASSWORD=secrets.token_urlsafe(32),
        E2E_MOCK_RESTART_WORKER="1",
        RABBITMQ_PROVIDER="mock",
        RUNTIME_RABBITMQ_USER="mock-publisher",
        PROVIDER_RABBITMQ_USER="mock-worker",
        RUNTIME_RABBITMQ_PASSWORD=secrets.token_urlsafe(32),
        PROVIDER_RABBITMQ_PASSWORD=secrets.token_urlsafe(32),
        MOCK_API_KEY=secrets.token_urlsafe(32),
        MOCK_STAGING_PASSWORD=secrets.token_urlsafe(32),
        MOCK_DOWNLOAD_PASSWORD=secrets.token_urlsafe(32),
        WORKER_SERVICE_ID="",
        WORKER_BOOTSTRAP_SECRET="",
    )
    # Dedicated report identity. The acceptance case deliberately stops ClickHouse
    # before starting Gateway; no connection must be attempted during startup.
    env["MOCK_ANALYTICS_READ"] = json.dumps({
        "host": "clickhouse",
        "database": "analytics",
        "username": "mock-report-reader",
        "password": secrets.token_hex(32),
        "timeout": 2,
    })
    env["E2E_CLICKHOUSE_STOPPED"] = "1"
    env["WORKER_BROKER_URL"] = (
        "amqp://mock-worker:" + env["PROVIDER_RABBITMQ_PASSWORD"] + "@rabbitmq:5672/%2F"
    )
    env["MOCK_DEVELOPMENT_KEYS"] = json.dumps(
        {"enabled": True, "active_key_id": "local-v1", "keys": {"local-v1": secrets.token_hex(32)}}
    )
    for name, endpoint, principal, password in (
        ("MOCK_MEDIA_STAGING", "http://minio:9000", "mock-staging", "MOCK_STAGING_PASSWORD"),
        (
            "MOCK_ASSET_DOWNLOAD",
            env["E2E_STORAGE_ORIGIN"],
            "mock-download",
            "MOCK_DOWNLOAD_PASSWORD",
        ),
    ):
        env[name] = json.dumps(
            {
                "endpoint_url": endpoint,
                "bucket": "user-generations",
                "access_key": principal,
                "secret_key": env[password],
            }
        )
    return env


def clickhouse_client(env):
    return COMPOSE + [
        "exec", "-T", "clickhouse", "clickhouse-client",
        "--user", "ai_analytics", "--password", env["CLICKHOUSE_PASSWORD"],
    ]


def wait_clickhouse(env):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            command(clickhouse_client(env) + ["--query", "SELECT 1"], env, timeout=5)
            return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            time.sleep(2)
    raise RuntimeError("Disposable ClickHouse did not become ready")


def prepare_analytics_reader(env):
    wait_clickhouse(env)
    command(COMPOSE + ["run", "--rm", "--build", "clickhouse-migrate"], env)
    password = json.loads(env["MOCK_ANALYTICS_READ"])["password"]
    # Generated hex only; no operator-provided SQL or credential literals in logs.
    require(
        len(password) == 64 and all(char in "0123456789abcdef" for char in password),
        "Invalid disposable report password",
    )
    statements = [
        f"CREATE USER `mock-report-reader` IDENTIFIED WITH sha256_password BY '{password}'"
    ]
    for table in (
        "domain_events", "billing_events", "provider_cost_events", "provider_health_events"
    ):
        statements.append(f"GRANT SELECT ON analytics.{table} TO `mock-report-reader`")
    command(
        clickhouse_client(env) + ["--multiquery"],
        env,
        data=";\n".join(statements) + ";\n",
        timeout=30,
    )


def verify_restored_analytics(env):
    wait_clickhouse(env)
    end = datetime.now(UTC) - timedelta(seconds=1)
    params = {"start": (end - timedelta(days=1)).isoformat(), "end": end.isoformat()}
    with httpx.Client(
        base_url="http://127.0.0.1:8000", timeout=20, trust_env=False, follow_redirects=False
    ) as client:
        login(client, env["E2E_ADMIN_EMAIL"], env["E2E_ADMIN_PASSWORD"])
        for report in ("generations", "billing", "provider-costs", "provider-health"):
            result = request(client, "GET", f"/admin/v1/analytics/{report}", params=params)
            # This stack deliberately does not start the analytics consumer.
            require(result["items"] == [], "Unexpected unprojected analytics history")
        request(client, "GET", "/health/ready")
    print("PASS: configured read-only Analytics API recovers without Gateway restart", flush=True)


def run():
    require(
        os.environ.get("E2E_MOCK_CONFIRM") == "disposable",
        "Set E2E_MOCK_CONFIRM=disposable to permit an isolated acceptance run",
    )
    require((ROOT / "uv.lock").is_file(), "Generate and review uv.lock before acceptance")
    require(
        bool(shutil.which("docker")) and bool(shutil.which("openssl")),
        "Docker Compose and OpenSSL required",
    )
    require(
        all(os.environ.get(name) for name in ("MOCK_MINIO_IMAGE", "MOCK_MINIO_MC_IMAGE")),
        "Provide trusted pinned MinIO server and client images",
    )
    project = "ai-mock-" + uuid4().hex[:12]
    print(f"Disposable project: {project}", flush=True)
    with TemporaryDirectory(prefix="ai-mock-tls-") as directory:
        env = configuration(project, directory)
        stage = "TLS generation"
        network_created = False
        try:
            generate_tls(directory, env)
            stage = "Compose validation"
            command(COMPOSE + ["config", "--quiet"], env)
            stage = "isolated network"
            command(["docker", "network", "create", env["GENERATION_NETWORK_NAME"]], env)
            network_created = True
            stage = "infrastructure startup"
            print(stage, flush=True)
            command(
                COMPOSE
                + [
                    "up",
                    "-d",
                    "--wait",
                    "--wait-timeout",
                    "120",
                    "postgres",
                    "redis-auth",
                    "redis-runtime",
                    "rabbitmq",
                    "clickhouse",
                    "minio",
                ],
                env,
            )
            for name in ("migrate", "minio-provision", "storage-init", "rabbitmq-provision"):
                stage = name
                print(f"Running {name}", flush=True)
                command(COMPOSE + ["run", "--rm", "--build", name], env)
            stage = "Scoped analytics reader bootstrap"
            prepare_analytics_reader(env)
            stage = "ClickHouse outage before API startup"
            command(COMPOSE + ["stop", "clickhouse"], env, timeout=60)
            print("ClickHouse stopped for paid generation acceptance", flush=True)
            stage = "API and HTTPS startup"
            print(stage, flush=True)
            command(
                COMPOSE
                + [
                    "up",
                    "-d",
                    "--build",
                    "--wait",
                    "--wait-timeout",
                    "120",
                    "api",
                    "control",
                    "storage-https",
                ],
                env,
            )
            stage = "disposable administrator"
            prepare_admin(env)
            stage = "catalog and worker bootstrap"
            print(stage, flush=True)
            subprocess.run(
                [sys.executable, "scripts/bootstrap_mock.py"],
                cwd=ROOT, env=env, timeout=900, check=True,
                stdout=subprocess.DEVNULL,
            )
            stage = "end-to-end acceptance"
            print(stage, flush=True)
            subprocess.run(
                [sys.executable, "scripts/e2e_mock.py"], cwd=ROOT, env=env, check=True, timeout=900
            )
            stage = "Analytics API recovery"
            command(COMPOSE + ["start", "clickhouse"], env, timeout=60)
            verify_restored_analytics(env)
            stage = "disposable cleanup"
            command(COMPOSE + ["down", "--volumes"], env)
            command(["docker", "network", "rm", env["GENERATION_NETWORK_NAME"]], env)
            print("PASS: isolated stack acceptance and cleanup")
        except Exception:
            # Keep failed test DB/containers for investigation. Stop HTTPS
            # before deleting the temporary local TLS directory.
            if network_created:
                try:
                    subprocess.run(
                        [
                            "docker",
                            "ps",
                            "-a",
                            "--filter",
                            f"label=com.docker.compose.project={project}",
                            "--format",
                            "{{.Names}} {{.Status}}",
                        ],
                        env=env,
                        timeout=15,
                        check=False,
                    )
                    diagnostic_sql = """
                    SELECT status, count(*) FROM generation.generations GROUP BY status;
                    SELECT status, count(*) FROM generation.generation_attempts GROUP BY status;
                    SELECT exchange_name, count(*) FROM integration.outbox
                    WHERE published_at IS NULL GROUP BY exchange_name;
                    """
                    subprocess.run(
                        COMPOSE + ["exec", "-T", "postgres", "psql", "-U",
                                   "bootstrap_admin", "-d", "ai_app", "-c", diagnostic_sql],
                        env=env, timeout=15, check=False,
                    )
                    for service in ("mock-worker", "control-runtime", "mock-health"):
                        result = subprocess.run(
                            COMPOSE + ["logs", "--no-color", "--tail", "80", service],
                            env=env, timeout=15, check=False, capture_output=True, text=True,
                        )
                        # Print only fixed, secret-free diagnostic messages.
                        for line in result.stdout.splitlines():
                            if any(marker in line for marker in (
                                "Mock worker stopped:",
                                "Control runtime job failed:",
                                "Control runtime stopped:",
                                "Worker operation deferred:",
                                "Outbox publication deferred:",
                                "Claimed execution unconfirmed:",
                                "Command handoff unconfirmed:",
                                "Mock health scheduler stopped",
                            )):
                                print(line, flush=True)
                    command(COMPOSE + ["stop", "storage-https"], env, timeout=30)
                except Exception:
                    pass
            raise RuntimeError(f"Acceptance failed at {stage}; inspect project {project}") from None


if __name__ == "__main__":
    try:
        run()
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit("Mock stack acceptance failed") from None
