from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes.incidents import get_incident_session
from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app
from app.models.incident import Incident

TOKEN = "a" * 43

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
}


@pytest.fixture
def incident():
    observed_at = datetime.now(UTC)

    return Incident(
        id=uuid4(),
        title="demo-api: Elevated error rate",
        description="HTTP error rate exceeded the critical threshold",
        service_name="demo-api",
        severity="critical",
        status="open",
        incident_kind="elevated_error_rate",
        first_observed_at=observed_at,
        last_observed_at=observed_at,
        created_at=observed_at,
    )


@pytest.fixture
def session(incident):
    database_session = Mock(spec=Session)

    database_session.scalars.return_value.all.return_value = [
        incident,
    ]

    database_session.get.return_value = incident

    return database_session


@pytest.fixture
def application(session):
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

    app.dependency_overrides[get_incident_session] = lambda: session

    return app


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client


def test_list_incidents_returns_persisted_incidents(
    client,
    session,
    incident,
):
    response = client.get(
        "/incidents",
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["limit"] == 20
    assert body["offset"] == 0
    assert len(body["items"]) == 1

    item = body["items"][0]

    assert item["id"] == str(incident.id)
    assert item["title"] == incident.title
    assert item["description"] == incident.description
    assert item["service_name"] == "demo-api"
    assert item["severity"] == "critical"
    assert item["status"] == "open"
    assert item["incident_kind"] == "elevated_error_rate"

    for field in (
        "first_observed_at",
        "last_observed_at",
        "created_at",
    ):
        assert datetime.fromisoformat(item[field]) == getattr(incident, field)

    session.scalars.assert_called_once()
    session.commit.assert_not_called()
    session.add.assert_not_called()


def test_list_incidents_returns_empty_collection(
    client,
    session,
):
    session.scalars.return_value.all.return_value = []

    response = client.get(
        "/incidents",
        headers=HEADERS,
    )

    assert response.status_code == 200

    assert response.json() == {
        "items": [],
        "limit": 20,
        "offset": 0,
    }


def test_list_incidents_applies_filter_and_pagination(
    client,
    session,
):
    response = client.get(
        "/incidents",
        headers=HEADERS,
        params={
            "status": "open",
            "limit": 5,
            "offset": 2,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["limit"] == 5
    assert body["offset"] == 2

    statement = session.scalars.call_args.args[0]

    compiled = statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )

    sql = " ".join(str(compiled).split())

    assert "opspilot.incidents.status = 'open'" in sql

    assert (
        "ORDER BY opspilot.incidents.created_at DESC, opspilot.incidents.id DESC"
    ) in sql

    assert "LIMIT 5" in sql
    assert "OFFSET 2" in sql


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"status": "unknown"},
    ],
)
def test_list_incidents_rejects_invalid_parameters(
    client,
    session,
    params,
):
    response = client.get(
        "/incidents",
        headers=HEADERS,
        params=params,
    )

    assert response.status_code == 422

    session.scalars.assert_not_called()


def test_retrieve_incident(
    client,
    session,
    incident,
):
    response = client.get(
        f"/incidents/{incident.id}",
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["id"] == str(incident.id)
    assert body["title"] == incident.title
    assert body["description"] == incident.description
    assert body["service_name"] == "demo-api"
    assert body["severity"] == "critical"
    assert body["status"] == "open"

    session.get.assert_called_once_with(
        Incident,
        incident.id,
    )

    session.commit.assert_not_called()
    session.add.assert_not_called()


def test_retrieve_legacy_incident(
    client,
    incident,
):
    incident.incident_kind = None
    incident.first_observed_at = None
    incident.last_observed_at = None

    response = client.get(
        f"/incidents/{incident.id}",
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["incident_kind"] is None
    assert body["first_observed_at"] is None
    assert body["last_observed_at"] is None


def test_retrieve_missing_incident(
    client,
    session,
):
    session.get.return_value = None

    response = client.get(
        f"/incidents/{uuid4()}",
        headers=HEADERS,
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Incident not found",
    }


def test_retrieve_incident_rejects_invalid_uuid(
    client,
    session,
):
    response = client.get(
        "/incidents/invalid-uuid",
        headers=HEADERS,
    )

    assert response.status_code == 422

    session.get.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["list", "detail"],
)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer incorrect-token"},
    ],
)
def test_incident_endpoints_require_authentication(
    client,
    session,
    incident,
    endpoint,
    headers,
):
    path = "/incidents" if endpoint == "list" else f"/incidents/{incident.id}"

    response = client.get(
        path,
        headers=headers,
    )

    assert response.status_code == 401

    assert response.headers["www-authenticate"] == "Bearer"

    session.scalars.assert_not_called()
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["list", "detail"],
)
def test_incident_endpoints_fail_closed(
    application,
    session,
    incident,
    endpoint,
):
    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=None,
        reviewer_id=None,
        _env_file=None,
    )

    path = "/incidents" if endpoint == "list" else f"/incidents/{incident.id}"

    with TestClient(application) as client:
        response = client.get(
            path,
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    session.scalars.assert_not_called()
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["list", "detail"],
)
def test_incident_endpoints_handle_disabled_database(
    application,
    incident,
    endpoint,
):
    application.dependency_overrides.pop(get_incident_session)

    path = "/incidents" if endpoint == "list" else f"/incidents/{incident.id}"

    with TestClient(application) as client:
        response = client.get(
            path,
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Incident data unavailable",
    }


@pytest.mark.parametrize(
    "endpoint",
    ["list", "detail"],
)
def test_incident_endpoints_sanitize_database_errors(
    client,
    session,
    incident,
    endpoint,
):
    error = SQLAlchemyError("Sensitive internal database information")

    session.scalars.side_effect = error
    session.get.side_effect = error

    path = "/incidents" if endpoint == "list" else f"/incidents/{incident.id}"

    response = client.get(
        path,
        headers=HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Incident data unavailable",
    }

    assert "Sensitive internal database information" not in response.text


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 200),
        ("database_error", 503),
        ("unauthorized", 401),
    ],
)
def test_incident_database_dependency_lifecycle(
    application,
    session,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_incident_session)

    factory = Mock(return_value=session)

    headers = HEADERS

    if outcome == "database_error":
        session.scalars.side_effect = SQLAlchemyError("Internal database failure")

    elif outcome == "unauthorized":
        headers = {}

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.get(
            "/incidents",
            headers=headers,
        )

    assert response.status_code == expected_status

    if outcome == "unauthorized":
        factory.assert_not_called()
        session.scalars.assert_not_called()
        session.close.assert_not_called()

    else:
        factory.assert_called_once()
        session.close.assert_called_once()
        session.commit.assert_not_called()

        if outcome == "database_error":
            session.rollback.assert_called_once()

            assert response.json() == {
                "detail": "Incident data unavailable",
            }

        else:
            session.rollback.assert_not_called()
