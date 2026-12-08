from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents.service import InvestigationService
from app.api.routes import investigations
from app.api.routes.investigations import (
    get_investigation_service,
    get_investigation_session,
)
from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app
from app.models.investigation import Investigation

TOKEN = "a" * 43

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
}


@pytest.fixture
def investigation():
    observed_at = datetime.now(UTC)

    incident_id = uuid4()

    return Investigation(
        id=uuid4(),
        incident_id=incident_id,
        model_name="openai/gpt-oss-20b",
        status="completed",
        incident_context={
            "incident_id": str(incident_id),
            "service_name": "demo-api",
            "incident_kind": "elevated_error_rate",
            "severity": "critical",
            "title": "Elevated HTTP error rate",
            "first_observed_at": observed_at.isoformat(),
            "last_observed_at": observed_at.isoformat(),
        },
        report={
            "status": "completed",
            "summary": "Elevated HTTP error rate observed",
            "hypotheses": [
                {
                    "statement": "Application requests are failing",
                    "confidence": "high",
                    "evidence_ids": ["E1"],
                }
            ],
            "recommended_actions": [
                "Inspect current operational metrics",
            ],
            "limitations": [
                "Root cause remains unconfirmed",
            ],
        },
        evidence=[
            {
                "evidence_id": "E1",
                "source": "prometheus",
                "observed_at": observed_at.isoformat(),
                "summary": "error_rate_percent=100%",
            }
        ],
        tool_calls_used=1,
        error_code=None,
        error_stage=None,
        created_at=observed_at,
    )


@pytest.fixture
def session(investigation):
    database_session = Mock(spec=Session)

    database_session.get.return_value = investigation

    return database_session


@pytest.fixture
def service(investigation):
    investigation_service = Mock(spec=InvestigationService)

    investigation_service.run.return_value = investigation.id

    return investigation_service


@pytest.fixture
def application(session, service):
    app = create_app(
        settings=Settings(
            environment="testing",
            database_enabled=False,
            redis_enabled=False,
        ),
    )

    app.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=TOKEN,
        reviewer_id="operator-test",
        _env_file=None,
    )

    app.dependency_overrides[get_investigation_session] = lambda: session

    app.dependency_overrides[get_investigation_service] = lambda: service

    return app


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client


def make_request(
    client,
    investigation,
    endpoint,
    headers,
):
    if endpoint == "create":
        return client.post(
            f"/incidents/{investigation.incident_id}/investigations",
            headers=headers,
        )

    return client.get(
        f"/investigations/{investigation.id}",
        headers=headers,
    )


def test_create_investigation(
    client,
    service,
    investigation,
):
    response = client.post(
        f"/incidents/{investigation.incident_id}/investigations",
        headers=HEADERS,
    )

    assert response.status_code == 201

    assert response.json() == {
        "investigation_id": str(investigation.id),
    }

    assert response.headers["location"] == (f"/investigations/{investigation.id}")

    service.run.assert_called_once_with(investigation.incident_id)


def test_create_investigation_handles_missing_incident(
    client,
    service,
    investigation,
):
    service.run.side_effect = LookupError("Incident not found")

    response = client.post(
        f"/incidents/{investigation.incident_id}/investigations",
        headers=HEADERS,
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Incident not found",
    }


def test_create_investigation_handles_ineligible_incident(
    client,
    service,
    investigation,
):
    service.run.side_effect = ValueError("Internal incident validation information")

    response = client.post(
        f"/incidents/{investigation.incident_id}/investigations",
        headers=HEADERS,
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Incident is not eligible for investigation",
    }

    assert "Internal incident validation information" not in response.text


def test_retrieve_completed_investigation(
    client,
    session,
    service,
    investigation,
):
    response = client.get(
        f"/investigations/{investigation.id}",
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["id"] == str(investigation.id)
    assert body["incident_id"] == str(investigation.incident_id)

    assert body["model_name"] == "openai/gpt-oss-20b"
    assert body["status"] == "completed"

    assert body["incident_context"]["service_name"] == "demo-api"

    assert body["report"] == investigation.report

    assert len(body["evidence"]) == 1
    assert body["evidence"][0]["evidence_id"] == "E1"
    assert body["evidence"][0]["source"] == "prometheus"

    assert body["evidence"][0]["summary"] == "error_rate_percent=100%"

    assert body["tool_calls_used"] == 1
    assert body["error_code"] is None
    assert body["error_stage"] is None

    assert datetime.fromisoformat(body["created_at"]) == investigation.created_at

    session.get.assert_called_once_with(
        Investigation,
        investigation.id,
    )

    session.commit.assert_not_called()
    session.add.assert_not_called()
    service.run.assert_not_called()


def test_retrieve_failed_investigation(
    client,
    investigation,
):
    investigation.status = "failed"
    investigation.report = None
    investigation.evidence = []
    investigation.tool_calls_used = None
    investigation.error_code = "provider_error"
    investigation.error_stage = "reason"

    response = client.get(
        f"/investigations/{investigation.id}",
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "failed"
    assert body["report"] is None
    assert body["evidence"] == []
    assert body["tool_calls_used"] is None
    assert body["error_code"] == "provider_error"
    assert body["error_stage"] == "reason"


def test_retrieve_insufficient_evidence_investigation(
    client,
    investigation,
):
    investigation.status = "insufficient_evidence"

    investigation.report = {
        "status": "insufficient_evidence",
        "summary": "Operational evidence unavailable",
        "hypotheses": [],
        "recommended_actions": [],
        "limitations": [
            "Insufficient operational evidence",
        ],
    }

    investigation.evidence = []
    investigation.tool_calls_used = 2

    response = client.get(
        f"/investigations/{investigation.id}",
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "insufficient_evidence"

    assert body["report"] == investigation.report
    assert body["evidence"] == []
    assert body["tool_calls_used"] == 2
    assert body["error_code"] is None


def test_retrieve_missing_investigation(
    client,
    session,
):
    session.get.return_value = None

    response = client.get(
        f"/investigations/{uuid4()}",
        headers=HEADERS,
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Investigation not found",
    }


@pytest.mark.parametrize(
    "endpoint",
    ["create", "detail"],
)
def test_investigation_endpoints_reject_invalid_uuid(
    client,
    session,
    service,
    endpoint,
):
    if endpoint == "create":
        response = client.post(
            "/incidents/invalid-uuid/investigations",
            headers=HEADERS,
        )

    else:
        response = client.get(
            "/investigations/invalid-uuid",
            headers=HEADERS,
        )

    assert response.status_code == 422

    service.run.assert_not_called()
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["create", "detail"],
)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer incorrect-token"},
    ],
)
def test_investigation_endpoints_require_authentication(
    client,
    session,
    service,
    investigation,
    endpoint,
    headers,
):
    response = make_request(
        client,
        investigation,
        endpoint,
        headers,
    )

    assert response.status_code == 401

    assert response.headers["www-authenticate"] == "Bearer"

    service.run.assert_not_called()
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["create", "detail"],
)
def test_investigation_endpoints_fail_closed(
    application,
    session,
    service,
    investigation,
    endpoint,
):
    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=None,
        reviewer_id=None,
        _env_file=None,
    )

    with TestClient(application) as client:
        response = make_request(
            client,
            investigation,
            endpoint,
            HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    service.run.assert_not_called()
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["create", "detail"],
)
def test_investigation_endpoints_handle_disabled_database(
    application,
    investigation,
    endpoint,
):
    application.dependency_overrides.pop(get_investigation_service)

    application.dependency_overrides.pop(get_investigation_session)

    with TestClient(application) as client:
        response = make_request(
            client,
            investigation,
            endpoint,
            HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Investigation data unavailable",
    }


@pytest.mark.parametrize(
    "endpoint",
    ["create", "detail"],
)
def test_investigation_endpoints_sanitize_database_errors(
    client,
    session,
    service,
    investigation,
    endpoint,
):
    error = SQLAlchemyError("Sensitive internal database information")

    session.get.side_effect = error
    service.run.side_effect = error

    response = make_request(
        client,
        investigation,
        endpoint,
        HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Investigation data unavailable",
    }

    assert "Sensitive internal database information" not in response.text


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 200),
        ("database_error", 503),
    ],
)
def test_investigation_session_lifecycle(
    application,
    session,
    investigation,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_investigation_session)

    factory = Mock(return_value=session)

    if outcome == "database_error":
        session.get.side_effect = SQLAlchemyError("Internal database failure")

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.get(
            f"/investigations/{investigation.id}",
            headers=HEADERS,
        )

    assert response.status_code == expected_status

    factory.assert_called_once()
    session.close.assert_called_once()
    session.commit.assert_not_called()

    if outcome == "database_error":
        session.rollback.assert_called_once()

    else:
        session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "network,prometheus_url,loki_url",
    [
        (
            "host",
            "http://127.0.0.1:9090",
            "http://127.0.0.1:3100",
        ),
        (
            "compose",
            "http://prometheus:9090",
            "http://loki:3100",
        ),
    ],
)
@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 201),
        ("database_error", 503),
        ("unauthorized", 401),
        ("invalid_uuid", 422),
    ],
)
def test_investigation_service_dependency_wiring(
    application,
    service,
    investigation,
    monkeypatch,
    outcome,
    expected_status,
    network,
    prometheus_url,
    loki_url,
):
    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        network,
    )

    application.dependency_overrides.pop(get_investigation_service)

    factory = Mock()

    llm_settings = SimpleNamespace(
        model="openai/gpt-oss-20b",
    )

    monitoring_settings = SimpleNamespace(
        http_timeout_seconds=5.0,
    )

    llm_config = Mock(return_value=llm_settings)

    monitoring_config = Mock(return_value=monitoring_settings)

    fault_config = Mock(
        return_value=SimpleNamespace(
            fault_token=None,
        )
    )

    model = Mock()

    llm_factory = Mock(return_value=model)

    prometheus_http = MagicMock()
    loki_http = MagicMock()

    prometheus_http.__enter__.return_value = prometheus_http
    loki_http.__enter__.return_value = loki_http

    http_client = Mock(
        side_effect=[
            prometheus_http,
            loki_http,
        ]
    )

    prometheus_client = Mock()
    loki_client = Mock()
    metrics_collector = Mock()
    tools = Mock()
    agent = Mock()

    prometheus_constructor = Mock(return_value=prometheus_client)

    loki_constructor = Mock(return_value=loki_client)

    metrics_constructor = Mock(return_value=metrics_collector)

    tools_constructor = Mock(return_value=tools)

    agent_constructor = Mock(return_value=agent)

    service_constructor = Mock(return_value=service)

    monkeypatch.setattr(
        investigations,
        "LLMSettings",
        llm_config,
    )

    monkeypatch.setattr(
        investigations,
        "MonitoringSettings",
        monitoring_config,
    )

    monkeypatch.setattr(
        investigations,
        "FaultCaptureSettings",
        fault_config,
    )

    monkeypatch.setattr(
        investigations,
        "create_llm",
        llm_factory,
    )

    monkeypatch.setattr(
        investigations,
        "HTTPClient",
        http_client,
    )

    monkeypatch.setattr(
        investigations,
        "PrometheusClient",
        prometheus_constructor,
    )

    monkeypatch.setattr(
        investigations,
        "LokiClient",
        loki_constructor,
    )

    monkeypatch.setattr(
        investigations,
        "MetricsCollector",
        metrics_constructor,
    )

    monkeypatch.setattr(
        investigations,
        "InvestigationTools",
        tools_constructor,
    )

    monkeypatch.setattr(
        investigations,
        "InvestigationAgent",
        agent_constructor,
    )

    monkeypatch.setattr(
        investigations,
        "InvestigationService",
        service_constructor,
    )

    headers = HEADERS

    incident_id = str(investigation.incident_id)

    if outcome == "database_error":
        service.run.side_effect = SQLAlchemyError("Sensitive database failure")

    elif outcome == "unauthorized":
        headers = {}

    elif outcome == "invalid_uuid":
        incident_id = "invalid-uuid"

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.post(
            f"/incidents/{incident_id}/investigations",
            headers=headers,
        )

    assert response.status_code == expected_status

    if outcome in ("unauthorized", "invalid_uuid"):
        llm_config.assert_not_called()
        monitoring_config.assert_not_called()
        llm_factory.assert_not_called()
        http_client.assert_not_called()
        service_constructor.assert_not_called()
        service.run.assert_not_called()

        return

    llm_config.assert_called_once()
    monitoring_config.assert_called_once()

    llm_factory.assert_called_once_with(llm_settings)

    assert http_client.call_args_list == [
        call(
            base_url=prometheus_url,
            timeout=5.0,
            trust_env=False,
        ),
        call(
            base_url=loki_url,
            timeout=5.0,
            trust_env=False,
        ),
    ]

    prometheus_constructor.assert_called_once_with(prometheus_http)

    loki_constructor.assert_called_once_with(loki_http)

    metrics_constructor.assert_called_once_with(prometheus_client)

    tools_constructor.assert_called_once_with(
        metrics_collector=metrics_collector,
        loki_client=loki_client,
    )

    agent_constructor.assert_called_once_with(
        model=model,
        tools=tools,
    )

    service_constructor.assert_called_once_with(
        agent=agent,
        session_factory=factory,
        model_name=llm_settings.model,
        fault_client=None,
    )

    service.run.assert_called_once_with(investigation.incident_id)

    prometheus_http.__enter__.assert_called_once()
    loki_http.__enter__.assert_called_once()

    prometheus_http.__exit__.assert_called_once()
    loki_http.__exit__.assert_called_once()

    if outcome == "database_error":
        assert response.json() == {
            "detail": "Investigation data unavailable",
        }


@pytest.mark.parametrize(
    "invalid_config",
    ["llm", "monitoring"],
)
def test_investigation_service_handles_invalid_configuration(
    application,
    service,
    investigation,
    monkeypatch,
    invalid_config,
):
    application.dependency_overrides.pop(get_investigation_service)

    error = ValidationError.from_exception_data(
        "Invalid configuration",
        [],
    )

    llm_config = Mock(
        return_value=SimpleNamespace(
            model="openai/gpt-oss-20b",
        )
    )

    monitoring_config = Mock(
        return_value=SimpleNamespace(
            http_timeout_seconds=5.0,
        )
    )

    if invalid_config == "llm":
        llm_config.side_effect = error

    else:
        monitoring_config.side_effect = error

    http_client = Mock()
    llm_factory = Mock()

    monkeypatch.setattr(
        investigations,
        "LLMSettings",
        llm_config,
    )

    monkeypatch.setattr(
        investigations,
        "MonitoringSettings",
        monitoring_config,
    )

    monkeypatch.setattr(
        investigations,
        "HTTPClient",
        http_client,
    )

    monkeypatch.setattr(
        investigations,
        "create_llm",
        llm_factory,
    )

    with TestClient(application) as client:
        application.state.session_factory = Mock()

        response = client.post(
            f"/incidents/{investigation.incident_id}/investigations",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Investigation service unavailable",
    }

    http_client.assert_not_called()
    llm_factory.assert_not_called()
    service.run.assert_not_called()


@pytest.mark.parametrize(
    "network,demo_url",
    [
        ("host", "http://127.0.0.1:8002"),
        ("compose", "http://demo-api:8000"),
    ],
)
def test_investigation_fault_client_uses_configured_network(
    application,
    service,
    investigation,
    monkeypatch,
    network,
    demo_url,
):
    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        network,
    )

    application.dependency_overrides.pop(
        get_investigation_service,
    )

    monkeypatch.setattr(
        investigations,
        "LLMSettings",
        Mock(
            return_value=SimpleNamespace(
                model="openai/gpt-oss-20b",
            ),
        ),
    )

    monkeypatch.setattr(
        investigations,
        "MonitoringSettings",
        Mock(
            return_value=SimpleNamespace(
                http_timeout_seconds=5.0,
            ),
        ),
    )

    monkeypatch.setattr(
        investigations,
        "FaultCaptureSettings",
        Mock(
            return_value=SimpleNamespace(
                fault_token=SecretStr("test-fault-token"),
            ),
        ),
    )

    clients = [MagicMock() for _ in range(3)]

    for client in clients:
        client.__enter__.return_value = client

    http_client = Mock(side_effect=clients)

    monkeypatch.setattr(
        investigations,
        "HTTPClient",
        http_client,
    )

    fault_client = Mock()

    fault_constructor = Mock(
        return_value=fault_client,
    )

    monkeypatch.setattr(
        investigations,
        "FaultControlClient",
        fault_constructor,
    )

    for name in (
        "create_llm",
        "PrometheusClient",
        "LokiClient",
        "MetricsCollector",
        "InvestigationTools",
        "InvestigationAgent",
    ):
        monkeypatch.setattr(
            investigations,
            name,
            Mock(),
        )

    service_constructor = Mock(
        return_value=service,
    )

    monkeypatch.setattr(
        investigations,
        "InvestigationService",
        service_constructor,
    )

    with TestClient(application) as client:
        application.state.session_factory = Mock()

        response = client.post(
            f"/incidents/{investigation.incident_id}/investigations",
            headers=HEADERS,
        )

    assert response.status_code == 201

    assert http_client.call_count == 3

    assert http_client.call_args_list[-1] == call(
        base_url=demo_url,
        timeout=5.0,
        trust_env=False,
        follow_redirects=False,
    )

    fault_constructor.assert_called_once_with(
        demo_http=clients[2],
        fault_token="test-fault-token",
    )

    assert service_constructor.call_args.kwargs["fault_client"] is fault_client

    for client in clients:
        client.__exit__.assert_called_once()


def test_investigation_dependency_rejects_invalid_service_network(
    application,
    service,
    investigation,
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        "invalid",
    )

    application.dependency_overrides.pop(
        get_investigation_service,
    )

    monkeypatch.setattr(
        investigations,
        "LLMSettings",
        Mock(
            return_value=SimpleNamespace(
                model="openai/gpt-oss-20b",
            ),
        ),
    )

    monkeypatch.setattr(
        investigations,
        "MonitoringSettings",
        Mock(
            return_value=SimpleNamespace(
                http_timeout_seconds=5.0,
            ),
        ),
    )

    monkeypatch.setattr(
        investigations,
        "FaultCaptureSettings",
        Mock(
            return_value=SimpleNamespace(
                fault_token=None,
            ),
        ),
    )

    http_client = Mock(
        side_effect=AssertionError(
            "HTTP initialization must not occur",
        ),
    )

    llm_factory = Mock()

    monkeypatch.setattr(
        investigations,
        "HTTPClient",
        http_client,
    )

    monkeypatch.setattr(
        investigations,
        "create_llm",
        llm_factory,
    )

    with TestClient(application) as client:
        application.state.session_factory = Mock()

        response = client.post(
            f"/incidents/{investigation.incident_id}/investigations",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Investigation service unavailable",
    }

    http_client.assert_not_called()
    llm_factory.assert_not_called()
    service.run.assert_not_called()


@pytest.fixture
def investigation_summary(investigation, session):
    summary = SimpleNamespace(
        id=investigation.id,
        incident_id=investigation.incident_id,
        incident_title="demo-api: Elevated error rate",
        service_name="demo-api",
        model_name=investigation.model_name,
        status=investigation.status,
        created_at=investigation.created_at,
    )

    session.execute.return_value.all.return_value = [summary]

    return summary


@pytest.mark.parametrize(
    "status",
    [
        "completed",
        "insufficient_evidence",
        "failed",
    ],
)
def test_list_investigations_returns_persisted_summaries(
    client,
    session,
    service,
    investigation_summary,
    status,
):
    investigation_summary.status = status

    response = client.get(
        "/investigations",
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"

    body = response.json()

    assert body["limit"] == 20
    assert body["offset"] == 0
    assert len(body["items"]) == 1

    item = body["items"][0]

    assert set(item) == {
        "id",
        "incident_id",
        "incident_title",
        "service_name",
        "model_name",
        "status",
        "created_at",
    }

    assert item["id"] == str(investigation_summary.id)
    assert item["incident_id"] == str(investigation_summary.incident_id)

    assert item["incident_title"] == investigation_summary.incident_title

    assert item["service_name"] == "demo-api"
    assert item["model_name"] == investigation_summary.model_name
    assert item["status"] == status

    assert (
        datetime.fromisoformat(item["created_at"]) == investigation_summary.created_at
    )

    session.execute.assert_called_once()
    session.commit.assert_not_called()
    session.add.assert_not_called()
    service.run.assert_not_called()


def test_list_investigations_returns_empty_collection(
    client,
    session,
    service,
):
    session.execute.return_value.all.return_value = []

    response = client.get(
        "/investigations",
        headers=HEADERS,
    )

    assert response.status_code == 200

    assert response.json() == {
        "items": [],
        "limit": 20,
        "offset": 0,
    }

    service.run.assert_not_called()


def test_list_investigations_applies_filters_and_pagination(
    client,
    session,
    investigation_summary,
):
    response = client.get(
        "/investigations",
        headers=HEADERS,
        params={
            "incident_id": str(investigation_summary.incident_id),
            "status": "completed",
            "limit": 5,
            "offset": 10,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["limit"] == 5
    assert body["offset"] == 10

    statement = session.execute.call_args.args[0]

    compiled = statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )

    sql = " ".join(str(compiled).split())

    assert "JOIN opspilot.incidents" in sql

    assert "opspilot.investigations.incident_id =" in sql

    assert str(investigation_summary.incident_id) in sql

    assert "opspilot.investigations.status = 'completed'" in sql

    assert (
        "ORDER BY opspilot.investigations.created_at DESC, "
        "opspilot.investigations.id DESC"
    ) in sql

    assert "LIMIT 5" in sql
    assert "OFFSET 10" in sql

    assert "opspilot.investigations.report" not in sql
    assert "opspilot.investigations.evidence" not in sql
    assert "opspilot.investigations.incident_context" not in sql


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"status": "unknown"},
        {"incident_id": "invalid-uuid"},
    ],
)
def test_list_investigations_rejects_invalid_parameters(
    client,
    session,
    service,
    params,
):
    response = client.get(
        "/investigations",
        headers=HEADERS,
        params=params,
    )

    assert response.status_code == 422

    session.execute.assert_not_called()
    service.run.assert_not_called()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer incorrect-token"},
    ],
)
def test_list_investigations_requires_authentication(
    client,
    session,
    service,
    headers,
):
    response = client.get(
        "/investigations",
        headers=headers,
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"

    session.execute.assert_not_called()
    service.run.assert_not_called()


def test_list_investigations_fails_closed_without_operator_configuration(
    application,
    session,
    service,
):
    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=None,
        reviewer_id=None,
        _env_file=None,
    )

    with TestClient(application) as client:
        response = client.get(
            "/investigations",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    session.execute.assert_not_called()
    service.run.assert_not_called()


def test_list_investigations_handles_disabled_database(
    application,
    service,
):
    application.dependency_overrides.pop(get_investigation_session)

    with TestClient(application) as client:
        response = client.get(
            "/investigations",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Investigation data unavailable",
    }

    service.run.assert_not_called()


def test_list_investigations_sanitizes_database_errors(
    client,
    session,
    service,
):
    session.execute.side_effect = SQLAlchemyError(
        "Sensitive internal database information"
    )

    response = client.get(
        "/investigations",
        headers=HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Investigation data unavailable",
    }

    assert "Sensitive internal database information" not in response.text

    session.commit.assert_not_called()
    service.run.assert_not_called()


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 200),
        ("database_error", 503),
    ],
)
def test_list_investigations_session_lifecycle(
    application,
    session,
    service,
    investigation_summary,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_investigation_session)

    factory = Mock(return_value=session)

    if outcome == "database_error":
        session.execute.side_effect = SQLAlchemyError("Internal database failure")

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.get(
            "/investigations",
            headers=HEADERS,
        )

    assert response.status_code == expected_status

    factory.assert_called_once()
    session.close.assert_called_once()
    session.commit.assert_not_called()
    service.run.assert_not_called()

    if outcome == "database_error":
        session.rollback.assert_called_once()

    else:
        session.rollback.assert_not_called()
