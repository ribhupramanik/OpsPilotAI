import pytest
from pydantic import ValidationError

from app.core.service_endpoints import ServiceEndpoints


@pytest.fixture(autouse=True)
def clear_service_environment(monkeypatch):
    monkeypatch.delenv(
        "OPSPILOT_SERVICE_NETWORK",
        raising=False,
    )


def test_service_endpoints_default_to_host_network():
    endpoints = ServiceEndpoints(_env_file=None)

    assert endpoints.network == "host"
    assert endpoints.demo_url == "http://127.0.0.1:8002"
    assert endpoints.prometheus_url == "http://127.0.0.1:9090"
    assert endpoints.loki_url == "http://127.0.0.1:3100"


@pytest.mark.parametrize(
    "network,demo_url,prometheus_url,loki_url",
    [
        (
            "host",
            "http://127.0.0.1:8002",
            "http://127.0.0.1:9090",
            "http://127.0.0.1:3100",
        ),
        (
            "compose",
            "http://demo-api:8000",
            "http://prometheus:9090",
            "http://loki:3100",
        ),
    ],
)
def test_service_endpoints_support_environment_configuration(
    monkeypatch,
    network,
    demo_url,
    prometheus_url,
    loki_url,
):
    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        network,
    )

    endpoints = ServiceEndpoints(_env_file=None)

    assert endpoints.network == network
    assert endpoints.demo_url == demo_url
    assert endpoints.prometheus_url == prometheus_url
    assert endpoints.loki_url == loki_url


@pytest.mark.parametrize(
    "network",
    [
        "",
        "invalid",
        "https://external.example.com",
    ],
)
def test_service_endpoints_reject_unknown_network_modes(
    monkeypatch,
    network,
):
    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        network,
    )

    with pytest.raises(ValidationError):
        ServiceEndpoints(_env_file=None)
