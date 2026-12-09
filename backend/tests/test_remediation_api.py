from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes import remediation
from app.api.routes.remediation import (
    get_remediation_service,
    get_remediation_session,
)
from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app
from app.models.remediation import RemediationAttempt
from app.remediation.service import RemediationService

TOKEN = "a" * 43

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
}


@pytest.fixture
def attempt():
    return RemediationAttempt(
        id=uuid4(),
        investigation_id=uuid4(),
        model_name="openai/gpt-oss-20b",
        status="planned",
        plan={
            "summary": "Inspect and conditionally recover the sandbox",
            "actions": [
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Investigate the observed failure",
                    "evidence_ids": ["E1"],
                }
                for action in (
                    "check_service_health",
                    "inspect_service_metrics",
                    "reset_demo_fault",
                )
            ],
            "limitations": [
                "Current conditions require verification",
            ],
        },
        abstention=None,
        risk_level="medium",
        changes_state=True,
        requires_approval=True,
        error_code=None,
        created_at=datetime.now(UTC),
    )


@pytest.fixture
def session(attempt):
    database_session = Mock(spec=Session)

    database_session.get.return_value = attempt

    return database_session


@pytest.fixture
def service(attempt):
    remediation_service = Mock(spec=RemediationService)

    remediation_service.run.return_value = attempt.id

    return remediation_service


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

    app.dependency_overrides[get_remediation_session] = lambda: session

    app.dependency_overrides[get_remediation_service] = lambda: service

    return app


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client


def make_request(
    client,
    attempt,
    endpoint,
    headers,
):
    if endpoint == "create":
        return client.post(
            f"/investigations/{attempt.investigation_id}/remediation-attempts",
            headers=headers,
        )

    return client.get(
        f"/remediation-attempts/{attempt.id}",
        headers=headers,
    )


def test_create_remediation_attempt(
    client,
    service,
    session,
    attempt,
):
    response = make_request(
        client,
        attempt,
        "create",
        HEADERS,
    )

    assert response.status_code == 201

    assert response.json() == {
        "attempt_id": str(attempt.id),
    }

    assert response.headers["location"] == (f"/remediation-attempts/{attempt.id}")

    service.run.assert_called_once_with(attempt.investigation_id)

    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_create_remediation_handles_missing_investigation(
    client,
    service,
    attempt,
):
    service.run.side_effect = LookupError("Investigation not found")

    response = make_request(
        client,
        attempt,
        "create",
        HEADERS,
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Investigation not found",
    }


def test_create_remediation_handles_ineligible_investigation(
    client,
    service,
    attempt,
):
    service.run.side_effect = ValueError(
        "Sensitive investigation validation information"
    )

    response = make_request(
        client,
        attempt,
        "create",
        HEADERS,
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Investigation is not eligible for remediation planning",
    }

    assert "Sensitive investigation validation information" not in response.text


@pytest.mark.parametrize(
    "outcome",
    [
        "planned",
        "read_only",
        "abstained",
        "failed",
    ],
)
def test_retrieve_remediation_attempt(
    client,
    session,
    service,
    attempt,
    outcome,
):
    if outcome == "read_only":
        attempt.plan = {
            **attempt.plan,
            "actions": [
                attempt.plan["actions"][0],
            ],
        }

        attempt.risk_level = "low"
        attempt.changes_state = False
        attempt.requires_approval = False

    elif outcome == "abstained":
        attempt.status = "abstained"
        attempt.plan = None

        attempt.abstention = {
            "summary": "No suitable recovery action identified",
            "limitations": [
                "Insufficient operational evidence",
            ],
        }

        attempt.risk_level = None
        attempt.changes_state = None
        attempt.requires_approval = None

    elif outcome == "failed":
        attempt.status = "failed"
        attempt.plan = None
        attempt.risk_level = None
        attempt.changes_state = None
        attempt.requires_approval = None
        attempt.error_code = "provider_error"

    response = make_request(
        client,
        attempt,
        "detail",
        HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["id"] == str(attempt.id)

    assert body["investigation_id"] == str(attempt.investigation_id)

    assert body["model_name"] == attempt.model_name
    assert body["status"] == attempt.status
    assert body["plan"] == attempt.plan
    assert body["abstention"] == attempt.abstention
    assert body["risk_level"] == attempt.risk_level
    assert body["changes_state"] is attempt.changes_state

    assert body["requires_approval"] is attempt.requires_approval

    assert body["error_code"] == attempt.error_code

    assert datetime.fromisoformat(body["created_at"]) == attempt.created_at

    session.get.assert_called_once_with(
        RemediationAttempt,
        attempt.id,
    )

    session.commit.assert_not_called()
    session.add.assert_not_called()
    service.run.assert_not_called()


def test_retrieve_missing_remediation_attempt(
    client,
    session,
):
    session.get.return_value = None

    response = client.get(
        f"/remediation-attempts/{uuid4()}",
        headers=HEADERS,
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Remediation attempt not found",
    }


@pytest.mark.parametrize(
    "endpoint",
    ["create", "detail"],
)
def test_remediation_endpoints_reject_invalid_uuid(
    client,
    session,
    service,
    endpoint,
):
    if endpoint == "create":
        response = client.post(
            "/investigations/invalid-uuid/remediation-attempts",
            headers=HEADERS,
        )

    else:
        response = client.get(
            "/remediation-attempts/invalid-uuid",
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
def test_remediation_endpoints_require_authentication(
    client,
    session,
    service,
    attempt,
    endpoint,
    headers,
):
    response = make_request(
        client,
        attempt,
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
def test_remediation_endpoints_fail_closed(
    application,
    session,
    service,
    attempt,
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
            attempt,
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
def test_remediation_endpoints_handle_disabled_database(
    application,
    attempt,
    endpoint,
):
    application.dependency_overrides.pop(get_remediation_service)

    application.dependency_overrides.pop(get_remediation_session)

    with TestClient(application) as client:
        response = make_request(
            client,
            attempt,
            endpoint,
            HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Remediation data unavailable",
    }


@pytest.mark.parametrize(
    "endpoint",
    ["create", "detail"],
)
def test_remediation_endpoints_sanitize_database_errors(
    client,
    session,
    service,
    attempt,
    endpoint,
):
    error = SQLAlchemyError("Sensitive internal database information")

    session.get.side_effect = error
    service.run.side_effect = error

    response = make_request(
        client,
        attempt,
        endpoint,
        HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Remediation data unavailable",
    }

    assert "Sensitive internal database information" not in response.text


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 200),
        ("database_error", 503),
    ],
)
def test_remediation_session_lifecycle(
    application,
    session,
    attempt,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_remediation_session)

    factory = Mock(return_value=session)

    if outcome == "database_error":
        session.get.side_effect = SQLAlchemyError("Internal database failure")

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.get(
            f"/remediation-attempts/{attempt.id}",
            headers=HEADERS,
        )

    assert response.status_code == expected_status

    factory.assert_called_once()
    session.close.assert_called_once()
    session.commit.assert_not_called()

    if outcome == "database_error":
        session.rollback.assert_called_once()

        assert response.json() == {
            "detail": "Remediation data unavailable",
        }

    else:
        session.rollback.assert_not_called()


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 201),
        ("database_error", 503),
        ("unauthorized", 401),
        ("invalid_uuid", 422),
    ],
)
def test_remediation_service_dependency_wiring(
    application,
    service,
    attempt,
    monkeypatch,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_remediation_service)

    factory = Mock()

    llm_settings = SimpleNamespace(
        model="openai/gpt-oss-20b",
    )

    llm_config = Mock(return_value=llm_settings)

    model = Mock()

    llm_factory = Mock(return_value=model)

    planner = Mock()

    planner_constructor = Mock(return_value=planner)

    service_constructor = Mock(return_value=service)

    monkeypatch.setattr(
        remediation,
        "LLMSettings",
        llm_config,
    )

    monkeypatch.setattr(
        remediation,
        "create_llm",
        llm_factory,
    )

    monkeypatch.setattr(
        remediation,
        "RemediationPlanner",
        planner_constructor,
    )

    monkeypatch.setattr(
        remediation,
        "RemediationService",
        service_constructor,
    )

    headers = HEADERS

    investigation_id = str(attempt.investigation_id)

    if outcome == "database_error":
        service.run.side_effect = SQLAlchemyError("Sensitive database failure")

    elif outcome == "unauthorized":
        headers = {}

    elif outcome == "invalid_uuid":
        investigation_id = "invalid-uuid"

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.post(
            f"/investigations/{investigation_id}/remediation-attempts",
            headers=headers,
        )

    assert response.status_code == expected_status

    if outcome in (
        "unauthorized",
        "invalid_uuid",
    ):
        llm_config.assert_not_called()
        llm_factory.assert_not_called()
        planner_constructor.assert_not_called()
        service_constructor.assert_not_called()
        service.run.assert_not_called()

        return

    llm_config.assert_called_once()

    llm_factory.assert_called_once_with(llm_settings)

    planner_constructor.assert_called_once_with(
        model=model,
    )

    service_constructor.assert_called_once_with(
        planner=planner,
        session_factory=factory,
        model_name="openai/gpt-oss-20b",
    )

    service.run.assert_called_once_with(attempt.investigation_id)

    if outcome == "database_error":
        assert response.json() == {
            "detail": "Remediation data unavailable",
        }

    else:
        assert response.json() == {
            "attempt_id": str(attempt.id),
        }

        assert response.headers["location"] == (f"/remediation-attempts/{attempt.id}")


def test_remediation_service_handles_invalid_configuration(
    application,
    service,
    attempt,
    monkeypatch,
):
    application.dependency_overrides.pop(get_remediation_service)

    error = ValidationError.from_exception_data(
        "Invalid LLM configuration",
        [],
    )

    llm_config = Mock(side_effect=error)

    llm_factory = Mock()
    planner_constructor = Mock()
    service_constructor = Mock()

    monkeypatch.setattr(
        remediation,
        "LLMSettings",
        llm_config,
    )

    monkeypatch.setattr(
        remediation,
        "create_llm",
        llm_factory,
    )

    monkeypatch.setattr(
        remediation,
        "RemediationPlanner",
        planner_constructor,
    )

    monkeypatch.setattr(
        remediation,
        "RemediationService",
        service_constructor,
    )

    with TestClient(application) as client:
        application.state.session_factory = Mock()

        response = client.post(
            f"/investigations/{attempt.investigation_id}/remediation-attempts",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Remediation service unavailable",
    }

    llm_config.assert_called_once()
    llm_factory.assert_not_called()
    planner_constructor.assert_not_called()
    service_constructor.assert_not_called()
    service.run.assert_not_called()


@pytest.fixture
def remediation_summary(attempt, session):
    summary = SimpleNamespace(
        id=attempt.id,
        investigation_id=attempt.investigation_id,
        incident_id=uuid4(),
        incident_title="demo-api: Elevated error rate",
        service_name="demo-api",
        model_name=attempt.model_name,
        status=attempt.status,
        risk_level=attempt.risk_level,
        changes_state=attempt.changes_state,
        requires_approval=attempt.requires_approval,
        created_at=attempt.created_at,
    )

    session.execute.return_value.all.return_value = [summary]

    return summary


@pytest.mark.parametrize(
    ("status", "risk", "changes_state", "requires_approval"),
    [
        ("planned", "medium", True, True),
        ("planned", "low", False, False),
        ("abstained", None, None, None),
        ("failed", None, None, None),
    ],
)
def test_list_remediation_attempts_returns_persisted_summaries(
    client,
    session,
    service,
    remediation_summary,
    status,
    risk,
    changes_state,
    requires_approval,
):
    remediation_summary.status = status
    remediation_summary.risk_level = risk
    remediation_summary.changes_state = changes_state
    remediation_summary.requires_approval = requires_approval

    response = client.get(
        "/remediation-attempts",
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
        "investigation_id",
        "incident_id",
        "incident_title",
        "service_name",
        "model_name",
        "status",
        "risk_level",
        "changes_state",
        "requires_approval",
        "created_at",
    }

    assert item["id"] == str(remediation_summary.id)

    assert item["investigation_id"] == str(remediation_summary.investigation_id)

    assert item["incident_id"] == str(remediation_summary.incident_id)

    assert item["incident_title"] == remediation_summary.incident_title
    assert item["service_name"] == remediation_summary.service_name
    assert item["model_name"] == remediation_summary.model_name
    assert item["status"] == status
    assert item["risk_level"] == risk
    assert item["changes_state"] is changes_state
    assert item["requires_approval"] is requires_approval

    assert datetime.fromisoformat(item["created_at"]) == remediation_summary.created_at

    session.execute.assert_called_once()
    session.commit.assert_not_called()
    session.add.assert_not_called()
    service.run.assert_not_called()


def test_list_remediation_attempts_returns_empty_collection(
    client,
    session,
    service,
):
    session.execute.return_value.all.return_value = []

    response = client.get(
        "/remediation-attempts",
        headers=HEADERS,
    )

    assert response.status_code == 200

    assert response.json() == {
        "items": [],
        "limit": 20,
        "offset": 0,
    }

    service.run.assert_not_called()


def test_list_remediation_attempts_applies_filters_and_pagination(
    client,
    session,
    remediation_summary,
):
    response = client.get(
        "/remediation-attempts",
        headers=HEADERS,
        params={
            "investigation_id": str(remediation_summary.investigation_id),
            "status": "planned",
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

    assert "JOIN opspilot.investigations" in sql
    assert "JOIN opspilot.incidents" in sql

    assert "opspilot.remediation_attempts.investigation_id =" in sql

    assert str(remediation_summary.investigation_id) in sql

    assert "opspilot.remediation_attempts.status = 'planned'" in sql

    assert (
        "ORDER BY opspilot.remediation_attempts.created_at DESC, "
        "opspilot.remediation_attempts.id DESC"
    ) in sql

    assert "LIMIT 5" in sql
    assert "OFFSET 10" in sql

    assert "opspilot.remediation_attempts.plan" not in sql
    assert "opspilot.remediation_attempts.abstention" not in sql
    assert "opspilot.remediation_attempts.error_code" not in sql
    assert "opspilot.investigations.report" not in sql
    assert "opspilot.investigations.evidence" not in sql


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"status": "unknown"},
        {"investigation_id": "invalid-uuid"},
    ],
)
def test_list_remediation_attempts_rejects_invalid_parameters(
    client,
    session,
    service,
    params,
):
    response = client.get(
        "/remediation-attempts",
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
def test_list_remediation_attempts_requires_authentication(
    client,
    session,
    service,
    headers,
):
    response = client.get(
        "/remediation-attempts",
        headers=headers,
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"

    session.execute.assert_not_called()
    service.run.assert_not_called()


def test_list_remediation_attempts_fails_closed_without_operator_configuration(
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
            "/remediation-attempts",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    session.execute.assert_not_called()
    service.run.assert_not_called()


def test_list_remediation_attempts_handles_disabled_database(
    application,
    service,
):
    application.dependency_overrides.pop(get_remediation_session)

    with TestClient(application) as client:
        response = client.get(
            "/remediation-attempts",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Remediation data unavailable",
    }

    service.run.assert_not_called()


def test_list_remediation_attempts_sanitizes_database_errors(
    client,
    session,
    service,
):
    session.execute.side_effect = SQLAlchemyError(
        "Sensitive internal database information"
    )

    response = client.get(
        "/remediation-attempts",
        headers=HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Remediation data unavailable",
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
def test_list_remediation_attempts_session_lifecycle(
    application,
    session,
    service,
    remediation_summary,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_remediation_session)

    factory = Mock(return_value=session)

    if outcome == "database_error":
        session.execute.side_effect = SQLAlchemyError("Internal database failure")

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.get(
            "/remediation-attempts",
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
