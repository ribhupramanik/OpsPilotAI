from dataclasses import replace
from datetime import UTC, datetime, timedelta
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


def test_resolve_eligible_incidents_locks_and_updates_candidates():
    session = Mock(spec=Session)

    first_id = uuid4()
    second_id = uuid4()

    locked = Mock()
    locked.scalars.return_value.all.return_value = [
        first_id,
        second_id,
    ]

    updated = Mock()
    updated.scalars.return_value.all.return_value = [
        first_id,
    ]

    session.execute.side_effect = [
        locked,
        updated,
    ]

    repository = IncidentRepository(session)

    healthy_since = OBSERVED_AT + timedelta(seconds=60)

    result = repository.resolve_eligible_incidents(
        service_name="demo-api",
        healthy_since=healthy_since,
    )

    assert result == (first_id,)

    assert session.execute.call_count == 2

    selection = session.execute.call_args_list[0].args[0]
    update = session.execute.call_args_list[1].args[0]

    selection_sql = str(
        selection.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    update_sql = str(
        update.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "SELECT" in selection_sql
    assert "FOR UPDATE" in selection_sql
    assert "ORDER BY" in selection_sql
    assert "demo-api" in selection_sql
    assert "last_observed_at <" in selection_sql

    for status in ("open", "investigating"):
        assert f"'{status}'" in selection_sql

    for kind in (
        "target_unavailable",
        "elevated_error_rate",
        "high_latency",
    ):
        assert f"'{kind}'" in selection_sql

    assert "UPDATE" in update_sql
    assert "SET status='resolved'" in update_sql
    assert "EXISTS" in update_sql
    assert "NOT" in update_sql
    assert "remediation_executions" in update_sql
    assert "remediation_attempts" in update_sql
    assert "investigations" in update_sql
    assert "RETURNING" in update_sql

    for status in (
        "pending",
        "running",
        "pending_recovery",
    ):
        assert f"'{status}'" in update_sql

    assert str(first_id) in update_sql
    assert str(second_id) in update_sql

    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_resolve_eligible_incidents_skips_update_without_candidates():
    session = Mock(spec=Session)

    session.execute.return_value.scalars.return_value.all.return_value = []

    repository = IncidentRepository(session)

    result = repository.resolve_eligible_incidents(
        service_name="demo-api",
        healthy_since=OBSERVED_AT,
    )

    assert result == ()

    session.execute.assert_called_once()
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "failure_stage",
    [
        "selection",
        "update",
    ],
)
def test_resolve_eligible_incidents_propagates_database_failure(
    failure_stage,
):
    session = Mock(spec=Session)

    locked = Mock()
    locked.scalars.return_value.all.return_value = [
        uuid4(),
    ]

    error = RuntimeError("Incident resolution database failure")

    if failure_stage == "selection":
        session.execute.side_effect = error
    else:
        session.execute.side_effect = [
            locked,
            error,
        ]

    repository = IncidentRepository(session)

    with pytest.raises(
        RuntimeError,
        match="Incident resolution database failure",
    ):
        repository.resolve_eligible_incidents(
            service_name="demo-api",
            healthy_since=OBSERVED_AT,
        )

    assert session.execute.call_count == (1 if failure_stage == "selection" else 2)

    session.commit.assert_not_called()
    session.rollback.assert_not_called()
