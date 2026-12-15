import importlib
import json
import os
import shutil
import ssl
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def launcher(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("mock_acceptance")


def test_disposable_configuration_has_distinct_credentials(launcher, tmp_path):
    env = launcher.configuration("ai-mock-fixture", str(tmp_path))
    assert env["COMPOSE_PROJECT_NAME"] == "ai-mock-fixture"
    assert env["GENERATION_NETWORK_NAME"] == "ai-mock-fixture-generation"
    assert len({env[name] for name in launcher.BASE_SECRETS}) == len(launcher.BASE_SECRETS)
    assert env["E2E_STORAGE_ORIGIN"] == "https://127.0.0.1:9443"
    staging = json.loads(env["MOCK_MEDIA_STAGING"])
    download = json.loads(env["MOCK_ASSET_DOWNLOAD"])
    assert staging["bucket"] == download["bucket"] == "user-generations"
    assert staging["access_key"] != download["access_key"]
    assert staging["secret_key"] != download["secret_key"]
    analytics = json.loads(env["MOCK_ANALYTICS_READ"])
    assert analytics["host"] == "clickhouse" and analytics["database"] == "analytics"
    assert analytics["username"] == "mock-report-reader"
    assert analytics["password"] not in {env[name] for name in launcher.BASE_SECRETS}
    assert env["E2E_CLICKHOUSE_STOPPED"] == "1"
    assert env["WORKER_SERVICE_ID"] == env["WORKER_BOOTSTRAP_SECRET"] == ""


@pytest.mark.skipif(shutil.which("openssl") is None, reason="OpenSSL required")
def test_local_tls_certificate(launcher, tmp_path):
    launcher.generate_tls(str(tmp_path), dict(os.environ))
    assert not (tmp_path / "ca.key").exists()
    assert (tmp_path / "server.key").stat().st_mode & 0o777 == 0o600
    args = ["openssl", "verify", "-purpose", "sslserver", "-CAfile", str(tmp_path / "ca.crt")]
    subprocess.run(
        args + ["-verify_ip", "127.0.0.1", str(tmp_path / "server.crt")],
        check=True,
        capture_output=True,
    )
    wrong_host = subprocess.run(
        args + ["-verify_ip", "127.0.0.2", str(tmp_path / "server.crt")],
        check=False,
        capture_output=True,
    )
    assert wrong_host.returncode != 0
    context = ssl.create_default_context(cafile=str(tmp_path / "ca.crt"))
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_storage_policies_scope_to_user_objects():
    for name, actions in (
        ("staging", {"s3:PutObject", "s3:GetObject"}),
        ("download", {"s3:GetObject"}),
    ):
        path = ROOT / "services" / "infra" / "minio" / f"{name}-policy.json"
        policy = json.loads(path.read_text())
        assert len(policy["Statement"]) == 1
        statement = policy["Statement"][0]
        assert statement["Effect"] == "Allow"
        assert set(statement["Action"]) == actions
        assert statement["Resource"] == ["arn:aws:s3:::user-generations/users/*"]


def test_acceptance_requires_explicit_disposable_confirmation(launcher, monkeypatch):
    monkeypatch.delenv("E2E_MOCK_CONFIRM", raising=False)
    with pytest.raises(RuntimeError, match="disposable"):
        launcher.run()
