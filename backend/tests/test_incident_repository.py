from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.incidents.detector import IncidentDetector
from app.incidents.repository import IncidentRepository
from app.observability.metrics import OperationalMetricsSnapshot

TIMESTAMP = 1796190895.0

OBSERVED_AT = datetime.fromtimestamp(
    TIMESTAMP,
    tz=UTC,
)


def make_detection(**overrides):
    snapshot = OperationalMetricsSnapshot(
        service_name="demo-api",
        evaluation_time=TIMESTAMP,
        availability=1.0,
        request_rate=4.8,
        error_rate_percent=0.0,
        p95_latency_seconds=0.0047,
        unavailable={},
    )

    return IncidentDetector().detect(replace(snapshot, **overrides))


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {
            "availability": None,
            "request_rate": None,
            "error_rate_percent": None,
            "p95_latency_seconds": None,
        },
    ],
)
def test_no_incident_candidates_produce_no_writes(overrides):
    session = Mock(spec=Session)

    repository = IncidentRepository(session)

    result = repository.persist_detection(make_detection(**overrides))

    assert result == ()

    session.execute.assert_not_called()
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "overrides, expected_kind, expected_severity",
    [
        (
            {"availability": 0.0},
            "target_unavailable",
            "critical",
        ),
        (
            {"error_rate_percent": 25.0},
            "elevated_error_rate",
            "high",
        ),
        (
            {"p95_latency_seconds": 1.475},
            "high_latency",
            "critical",
        ),
    ],
)
def test_incident_candidate_generates_postgres_upsert(
    overrides,
    expected_kind,
    expected_severity,
):
    session = Mock(spec=Session)

    incident_id = uuid4()

    session.execute.return_value.scalar_one.return_value = incident_id

    repository = IncidentRepository(session)

    result = repository.persist_detection(make_detection(**overrides))

    assert result == (incident_id,)

    session.execute.assert_called_once()

    statement = session.execute.call_args.args[0]

    compiled = statement.compile(dialect=postgresql.dialect())

    parameters = compiled.params

    assert parameters["service_name"] == "demo-api"
    assert parameters["incident_kind"] == expected_kind
    assert parameters["severity"] == expected_severity
    assert parameters["status"] == "open"

    assert parameters["first_observed_at"] == OBSERVED_AT
    assert parameters["last_observed_at"] == OBSERVED_AT

    assert parameters["title"]
    assert parameters["description"]

    sql = str(compiled)

    assert "ON CONFLICT" in sql
    assert "DO UPDATE" in sql

    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_simultaneous_incidents_return_separate_ids():
    session = Mock(spec=Session)

    first_id = uuid4()
    second_id = uuid4()

    first_result = Mock()
    first_result.scalar_one.return_value = first_id

    second_result = Mock()
    second_result.scalar_one.return_value = second_id

    session.execute.side_effect = [
        first_result,
        second_result,
    ]

    repository = IncidentRepository(session)

    result = repository.persist_detection(
        make_detection(
            error_rate_percent=100.0,
            p95_latency_seconds=1.475,
        )
    )

    assert result == (first_id, second_id)
    assert session.execute.call_count == 2

    kinds = [
        call.args[0].compile(dialect=postgresql.dialect()).params["incident_kind"]
        for call in session.execute.call_args_list
    ]

    assert kinds == [
        "elevated_error_rate",
        "high_latency",
    ]

    session.commit.assert_not_called()


def test_database_failure_is_not_silently_ignored():
    session = Mock(spec=Session)

    session.execute.side_effect = RuntimeError("Database unavailable")

    repository = IncidentRepository(session)

    with pytest.raises(
        RuntimeError,
        match="Database unavailable",
    ):
        repository.persist_detection(
            make_detection(
                error_rate_percent=100.0,
            )
        )

    session.commit.assert_not_called()
    session.rollback.assert_not_called()
