from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes import execution as execution_routes
from app.api.routes.execution import get_execution_service
from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app
from app.monitoring.runtime import MonitoringSettings
from app.remediation.execution_repository import ExecutionConflictError
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.execution_schemas import ExecutionRequest
from app.remediation.execution_service import ExecutionService
from app.remediation.fault_config import FaultCaptureSettings

OPERATOR_TOKEN = "a" * 64
OPERATOR_ID = "execution-test-operator"
FINGERPRINT = "b" * 64


@pytest.fixture
def execution_service():
    return Mock(spec=ExecutionService)


@pytest.fixture
def service_dependency(execution_service):
    return Mock(return_value=execution_service)


@pytest.fixture
def application(service_dependency):
    application = create_app(
        settings=Settings(
            database_enabled=False,
            redis_enabled=False,
            _env_file=None,
        ),
    )

    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=OPERATOR_TOKEN,
        reviewer_id=OPERATOR_ID,
        _env_file=None,
    )

    application.dependency_overrides[get_execution_service] = lambda: (
        service_dependency()
    )

    return application


@pytest.fixture
def client(application):
    with TestClient(application) as client:
        yield client


@pytest.fixture
def attempt_id():
    return uuid4()


@pytest.fixture
def authorization_headers():
    return {
        "Authorization": f"Bearer {OPERATOR_TOKEN}",
    }


def execution_url(attempt_id):
    return f"/remediation-attempts/{attempt_id}/executions"


def test_create_execution_returns_created_response(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_id = uuid4()

    execution_service.run.return_value = execution_id

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 201

    assert response.json() == {
        "execution_id": str(execution_id),
    }

    assert response.headers["Location"] == (f"/executions/{execution_id}")

    assert response.headers["Cache-Control"] == "no-store"

    execution_service.run.assert_called_once_with(
        attempt_id=attempt_id,
        request=ExecutionRequest(
            review_fingerprint=FINGERPRINT,
        ),
        operator_id=OPERATOR_ID,
    )


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer invalid-token"},
        {"Authorization": "Basic invalid-token"},
    ],
)
def test_create_execution_requires_operator_authentication(
    client,
    execution_service,
    service_dependency,
    attempt_id,
    headers,
):
    response = client.post(
        execution_url(attempt_id),
        headers=headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 401

    assert response.json() == {
        "detail": "Invalid operator credentials",
    }

    assert response.headers["WWW-Authenticate"] == "Bearer"

    service_dependency.assert_not_called()

    execution_service.run.assert_not_called()


def test_create_execution_rejects_unconfigured_operator(
    application,
    execution_service,
    service_dependency,
    attempt_id,
    authorization_headers,
):
    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=None,
        reviewer_id=None,
        _env_file=None,
    )

    with TestClient(application) as client:
        response = client.post(
            execution_url(attempt_id),
            headers=authorization_headers,
            json={
                "review_fingerprint": FINGERPRINT,
            },
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    service_dependency.assert_not_called()

    execution_service.run.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"review_fingerprint": ""},
        {"review_fingerprint": "a" * 63},
        {"review_fingerprint": "a" * 65},
        {"review_fingerprint": "z" * 64},
        {"review_fingerprint": None},
        {
            "review_fingerprint": FINGERPRINT,
            "operator_id": "unauthorized-operator",
        },
        {
            "review_fingerprint": FINGERPRINT,
            "skip_approval": True,
        },
    ],
)
def test_create_execution_rejects_invalid_payload(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
    payload,
):
    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json=payload,
    )

    assert response.status_code == 422

    execution_service.run.assert_not_called()


def test_create_execution_rejects_invalid_attempt_identity(
    client,
    execution_service,
    authorization_headers,
):
    response = client.post(
        execution_url("invalid-uuid"),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 422

    execution_service.run.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        LookupError("Remediation attempt not found"),
        LookupError("Investigation not found"),
        LookupError("Incident not found"),
    ],
)
def test_create_execution_handles_missing_authorization_records(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
    error,
):
    execution_service.run.side_effect = error

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Execution authorization records not found",
    }

    execution_service.run.assert_called_once()


def test_create_execution_handles_duplicate_execution(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_service.run.side_effect = ExecutionConflictError(
        "Synthetic execution conflict",
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Remediation execution conflict",
    }

    execution_service.run.assert_called_once()


@pytest.mark.parametrize(
    "error_code",
    [
        "approval_required",
        "approval_not_granted",
        "approval_fingerprint_mismatch",
        "review_fingerprint_mismatch",
        "incident_not_active",
        "attempt_not_eligible",
        "policy_rejected",
    ],
)
def test_create_execution_handles_safety_rejection(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
    error_code,
):
    execution_service.run.side_effect = ExecutionSafetyError(
        error_code,
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Remediation execution rejected",
    }

    execution_service.run.assert_called_once()


def test_create_execution_handles_database_failure(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_service.run.side_effect = SQLAlchemyError(
        "Sensitive synthetic database failure",
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Execution data unavailable",
    }

    assert "Sensitive synthetic" not in response.text

    execution_service.run.assert_called_once()


def test_create_execution_handles_internal_validation_failure(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_service.run.side_effect = ValueError(
        "Sensitive internal execution failure",
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 500

    assert response.json() == {
        "detail": "Execution processing failed",
    }

    assert "Sensitive internal" not in response.text

    execution_service.run.assert_called_once()


@pytest.fixture
def execution_dependency_harness(monkeypatch):
    factory = Mock()

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                session_factory=factory,
            ),
        ),
    )

    monitoring_factory = Mock(
        return_value=MonitoringSettings(
            interval_seconds=15,
            http_timeout_seconds=5,
            _env_file=None,
        ),
    )

    fault_factory = Mock(
        return_value=FaultCaptureSettings(
            fault_token="c" * 64,
            _env_file=None,
        ),
    )

    monkeypatch.setattr(
        execution_routes,
        "MonitoringSettings",
        monitoring_factory,
    )

    monkeypatch.setattr(
        execution_routes,
        "FaultCaptureSettings",
        fault_factory,
    )

    clients = []

    def create_http_client(**kwargs):
        client = httpx.Client(**kwargs)

        clients.append(client)

        return client

    http_factory = Mock(
        side_effect=create_http_client,
    )

    monkeypatch.setattr(
        execution_routes,
        "HTTPClient",
        http_factory,
    )

    constructors = {}

    for name in (
        "PrometheusClient",
        "MetricsCollector",
        "LokiClient",
        "InvestigationTools",
        "FaultControlClient",
        "ActionDispatcher",
        "ExecutionService",
    ):
        constructor = Mock(
            wraps=getattr(
                execution_routes,
                name,
            ),
        )

        monkeypatch.setattr(
            execution_routes,
            name,
            constructor,
        )

        constructors[name] = constructor

    return SimpleNamespace(
        request=request,
        factory=factory,
        monitoring_factory=monitoring_factory,
        fault_factory=fault_factory,
        http_factory=http_factory,
        clients=clients,
        constructors=constructors,
    )


@pytest.mark.parametrize(
    "missing_factory",
    [
        "none",
        "absent",
    ],
)
def test_execution_dependency_requires_database(
    execution_dependency_harness,
    missing_factory,
):
    harness = execution_dependency_harness

    if missing_factory == "absent":
        del harness.request.app.state.session_factory

    else:
        harness.request.app.state.session_factory = None

    dependency = get_execution_service(
        harness.request,
    )

    with pytest.raises(HTTPException) as captured:
        next(dependency)

    assert captured.value.status_code == 503

    assert captured.value.detail == ("Execution data unavailable")

    harness.monitoring_factory.assert_not_called()

    harness.fault_factory.assert_not_called()

    harness.http_factory.assert_not_called()


@pytest.mark.parametrize(
    "invalid_configuration",
    [
        "monitoring",
        "fault",
    ],
)
def test_execution_dependency_rejects_invalid_configuration(
    execution_dependency_harness,
    invalid_configuration,
):
    harness = execution_dependency_harness

    if invalid_configuration == "monitoring":
        harness.monitoring_factory.side_effect = lambda: MonitoringSettings(
            http_timeout_seconds=0,
            _env_file=None,
        )

    else:
        harness.fault_factory.side_effect = lambda: FaultCaptureSettings(
            fault_token="",
            _env_file=None,
        )

    dependency = get_execution_service(
        harness.request,
    )

    with pytest.raises(HTTPException) as captured:
        next(dependency)

    assert captured.value.status_code == 503

    assert captured.value.detail == ("Execution service unavailable")

    harness.http_factory.assert_not_called()

    for constructor in harness.constructors.values():
        constructor.assert_not_called()


def test_execution_dependency_requires_fault_token(
    execution_dependency_harness,
):
    harness = execution_dependency_harness

    harness.fault_factory.return_value = FaultCaptureSettings(
        fault_token=None,
        _env_file=None,
    )

    dependency = get_execution_service(
        harness.request,
    )

    with pytest.raises(HTTPException) as captured:
        next(dependency)

    assert captured.value.status_code == 503

    assert captured.value.detail == ("Execution service unavailable")

    harness.http_factory.assert_not_called()

    for constructor in harness.constructors.values():
        constructor.assert_not_called()


@pytest.mark.parametrize(
    "network,urls",
    [
        (
            "host",
            (
                "http://127.0.0.1:8002",
                "http://127.0.0.1:9090",
                "http://127.0.0.1:3100",
            ),
        ),
        (
            "compose",
            (
                "http://demo-api:8000",
                "http://prometheus:9090",
                "http://loki:3100",
            ),
        ),
    ],
)
def test_execution_dependency_constructs_service(
    execution_dependency_harness,
    monkeypatch,
    network,
    urls,
):
    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        network,
    )
    harness = execution_dependency_harness

    dependency = get_execution_service(
        harness.request,
    )

    try:
        service = next(dependency)

        assert isinstance(
            service,
            ExecutionService,
        )

        harness.monitoring_factory.assert_called_once_with()

        harness.fault_factory.assert_called_once_with()

        assert harness.http_factory.call_count == 3

        assert [call.kwargs for call in harness.http_factory.call_args_list] == [
            {
                "base_url": url,
                "timeout": 5,
                "trust_env": False,
                "follow_redirects": False,
            }
            for url in urls
        ]

        demo_http, prometheus_http, loki_http = harness.clients

        assert all(not client.is_closed for client in harness.clients)

        constructors = harness.constructors

        constructors["PrometheusClient"].assert_called_once_with(
            prometheus_http,
        )

        constructors["LokiClient"].assert_called_once_with(
            loki_http,
        )

        constructors["FaultControlClient"].assert_called_once_with(
            demo_http=demo_http,
            fault_token="c" * 64,
        )

        dispatcher_arguments = constructors["ActionDispatcher"].call_args.kwargs

        assert dispatcher_arguments["demo_http"] is demo_http

        constructors["MetricsCollector"].assert_called_once_with(
            dispatcher_arguments["prometheus_client"],
        )

        investigation_arguments = constructors["InvestigationTools"].call_args.kwargs

        assert (
            investigation_arguments["metrics_collector"]
            is dispatcher_arguments["metrics_collector"]
        )

        service_arguments = constructors["ExecutionService"].call_args.kwargs

        assert service_arguments["session_factory"] is harness.factory

        assert service_arguments["dispatcher"] is service._dispatcher

        clock = service_arguments["clock"]

        before = datetime.now(UTC)

        timestamp = clock()

        after = datetime.now(UTC)

        assert before <= timestamp <= after

        assert timestamp.tzinfo is UTC

        for constructor in constructors.values():
            constructor.assert_called_once()

        harness.factory.assert_not_called()

        with pytest.raises(StopIteration):
            next(dependency)

    finally:
        dependency.close()

    assert all(client.is_closed for client in harness.clients)


def test_execution_dependency_closes_clients_on_failure(
    execution_dependency_harness,
):
    harness = execution_dependency_harness

    dependency = get_execution_service(
        harness.request,
    )

    try:
        next(dependency)

        assert len(harness.clients) == 3

        error = RuntimeError(
            "Synthetic execution request failure",
        )

        with pytest.raises(RuntimeError) as captured:
            dependency.throw(error)

        assert captured.value is error

    finally:
        dependency.close()

    assert all(client.is_closed for client in harness.clients)


def test_execution_dependency_closes_clients_on_early_exit(
    execution_dependency_harness,
):
    harness = execution_dependency_harness

    dependency = get_execution_service(
        harness.request,
    )

    try:
        next(dependency)

        assert len(harness.clients) == 3

    finally:
        dependency.close()

    assert all(client.is_closed for client in harness.clients)


def test_execution_dependency_cleans_up_partial_initialization(
    execution_dependency_harness,
):
    harness = execution_dependency_harness

    create_client = harness.http_factory.side_effect

    def fail_during_initialization(**kwargs):
        if len(harness.clients) == 2:
            raise RuntimeError(
                "Synthetic HTTP client initialization failure",
            )

        return create_client(**kwargs)

    harness.http_factory.side_effect = fail_during_initialization

    dependency = get_execution_service(
        harness.request,
    )

    with pytest.raises(
        RuntimeError,
        match="Synthetic HTTP client initialization failure",
    ):
        next(dependency)

    assert len(harness.clients) == 2

    assert all(client.is_closed for client in harness.clients)

    for constructor in harness.constructors.values():
        constructor.assert_not_called()


def test_create_execution_without_database_configuration(
    application,
    client,
    attempt_id,
    authorization_headers,
):
    del application.dependency_overrides[get_execution_service]

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Execution data unavailable",
    }


def test_execution_dependency_rejects_invalid_service_network(
    execution_dependency_harness,
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        "invalid",
    )

    harness = execution_dependency_harness

    dependency = get_execution_service(
        harness.request,
    )

    try:
        with pytest.raises(HTTPException) as captured:
            next(dependency)

        assert captured.value.status_code == 503

        assert captured.value.detail == ("Execution service unavailable")

        harness.http_factory.assert_not_called()

        for constructor in harness.constructors.values():
            constructor.assert_not_called()

    finally:
        dependency.close()
