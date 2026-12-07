from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app

TOKEN = "a" * 43

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
}


@pytest.fixture
def session():
    return Mock(spec=Session)


@pytest.fixture
def application():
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

    return app


@pytest.fixture
def client(application, session):
    with TestClient(application) as test_client:
        application.state.session_factory = Mock(
            return_value=session,
        )

        yield test_client


@pytest.mark.parametrize(
    ("counts", "activity"),
    [
        ((12, 4, 2), (1, 0, 3, 2, 0, 4, 2)),
        ((0, 0, 0), (0, 0, 0, 0, 0, 0, 0)),
    ],
)
def test_dashboard_returns_operational_summary(
    client,
    session,
    counts,
    activity,
):
    session.execute.return_value.one.return_value = (
        *counts,
        *activity,
    )

    response = client.get(
        "/dashboard/summary",
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"

    body = response.json()

    assert body["active_incidents"] == counts[0]
    assert body["pending_approvals"] == counts[1]
    assert body["active_recoveries"] == counts[2]

    generated_at = datetime.fromisoformat(
        body["generated_at"],
    )

    assert generated_at.utcoffset() == timedelta(0)

    assert abs(datetime.now(UTC) - generated_at) < timedelta(seconds=10)

    expected_dates = [
        (generated_at.date() - timedelta(days=6 - index)).isoformat()
        for index in range(7)
    ]

    assert body["incident_activity"] == [
        {
            "date": date,
            "count": count,
        }
        for date, count in zip(
            expected_dates,
            activity,
            strict=True,
        )
    ]

    session.execute.assert_called_once()
    session.commit.assert_not_called()
    session.add.assert_not_called()
    session.delete.assert_not_called()
    session.close.assert_called_once()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer incorrect-token"},
    ],
)
def test_dashboard_requires_operator_authentication(
    client,
    application,
    session,
    headers,
):
    response = client.get(
        "/dashboard/summary",
        headers=headers,
    )

    assert response.status_code == 401

    assert response.headers["www-authenticate"] == "Bearer"

    application.state.session_factory.assert_not_called()
    session.execute.assert_not_called()


def test_dashboard_fails_closed_without_operator_configuration(
    client,
    application,
    session,
):
    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=None,
        reviewer_id=None,
        _env_file=None,
    )

    response = client.get(
        "/dashboard/summary",
        headers=HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    session.execute.assert_not_called()


def test_dashboard_handles_disabled_database(
    application,
):
    with TestClient(application) as client:
        response = client.get(
            "/dashboard/summary",
            headers=HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Dashboard data unavailable",
    }


def test_dashboard_sanitizes_database_errors(
    client,
    session,
):
    session.execute.side_effect = SQLAlchemyError(
        "Sensitive internal database information",
    )

    response = client.get(
        "/dashboard/summary",
        headers=HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Dashboard data unavailable",
    }

    assert "Sensitive internal database information" not in response.text

    session.rollback.assert_called_once()
    session.close.assert_called_once()
    session.commit.assert_not_called()
