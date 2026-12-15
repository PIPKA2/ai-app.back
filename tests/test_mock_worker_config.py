from uuid import uuid4

import pytest
from mock_upstream.worker_config import MockWorkerConfig
from pydantic import ValidationError


def settings(**overrides):
    return MockWorkerConfig(
        **{
            "control_url": "http://control:8001",
            "mock_upstream_url": "http://mock-upstream:8000",
            "worker_service_id": uuid4(),
            "worker_bootstrap_secret": "fixture-bootstrap",
            "worker_broker_url": "amqp://fixture:fixture@rabbitmq/",
            **overrides,
        }
    )


def test_valid_settings_hide_secrets():
    config = settings()
    assert config.worker_interval == 1
    assert config.worker_error_interval == 5
    assert "fixture-bootstrap" not in repr(config)
    assert "amqp://" not in repr(config)


@pytest.mark.parametrize(
    "origin",
    [
        "http://control:8001/path",
        "http://user:pass@control:8001/",
        "http://control:8001/?token=fixture",
        "http://control:8001/#fragment",
    ],
)
@pytest.mark.parametrize("field", ["control_url", "mock_upstream_url"])
def test_origin_only(field, origin):
    with pytest.raises(ValidationError):
        settings(**{field: origin})


@pytest.mark.parametrize("interval", [0, -1, float("inf"), float("nan")])
def test_invalid_interval(interval):
    with pytest.raises(ValidationError):
        settings(worker_interval=interval)
