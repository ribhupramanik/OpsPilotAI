from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.incidents.detector import IncidentDetector
from app.monitoring.cycle import (
    MonitoringCycle,
    MonitoringResult,
)
from app.observability.loki import (
    LokiClient,
    LokiLogEntry,
    LokiQueryError,
)
from app.observability.metrics import (
    MetricsCollector,
    OperationalMetricsSnapshot,
)

TIMESTAMP = 1796190895.0

END_NS = 1796190895000000000
START_NS = END_NS - 60_000_000_000

LOG_QUERY = (
    '{service="demo-api",environment="sandbox"}'
    ' | json | path="/orders/{order_id}"'
    ' | __error__=""'
)


@pytest.fixture
def monitoring():
    snapshot = OperationalMetricsSnapshot(
        service_name="demo-api",
        evaluation_time=TIMESTAMP,
        availability=1.0,
        request_rate=4.8,
        error_rate_percent=0.0,
        p95_latency_seconds=0.0047,
        unavailable={},
    )

    collector = Mock(spec=MetricsCollector)
    collector.collect.return_value = snapshot

    loki = Mock(spec=LokiClient)
    loki.query_range.return_value = []

    session = Mock(spec=Session)

    incident_id = uuid4()

    session.execute.return_value.scalar_one.return_value = incident_id

    session.execute.return_value.scalars.return_value.all.return_value = []

    factory = Mock(return_value=session)

    cycle = MonitoringCycle(
        metrics_collector=collector,
        incident_detector=IncidentDetector(),
        loki_client=loki,
        session_factory=factory,
    )

    return Mock(
        cycle=cycle,
        collector=collector,
        loki=loki,
        session=session,
        factory=factory,
        snapshot=snapshot,
        incident_id=incident_id,
    )


def set_snapshot(monitoring, **overrides):
    snapshot = replace(
        monitoring.snapshot,
        **overrides,
    )

    monitoring.collector.collect.return_value = snapshot

    return snapshot


def make_log(timestamp_ns=END_NS - 1000):
    return LokiLogEntry(
        labels={
            "service": "demo-api",
            "environment": "sandbox",
        },
        timestamp_ns=timestamp_ns,
        line='{"level":"ERROR","status_code":503}',
    )


@pytest.mark.parametrize(
    "overrides, expected_status",
    [
        ({}, "healthy"),
        (
            {
                "availability": None,
                "request_rate": None,
                "error_rate_percent": None,
                "p95_latency_seconds": None,
            },
            "insufficient_evidence",
        ),
    ],
)
def test_no_incident_skips_logs_and_database(
    monitoring,
    overrides,
    expected_status,
):
    snapshot = set_snapshot(
        monitoring,
        **overrides,
    )

    result = monitoring.cycle.run_once(
        evaluation_time=TIMESTAMP,
    )

    assert isinstance(result, MonitoringResult)
    assert result.snapshot == snapshot
    assert result.detection.status == expected_status
    assert result.incident_ids == ()
    assert result.logs == ()
    assert result.log_evidence_status == "not_requested"

    monitoring.collector.collect.assert_called_once_with(
        evaluation_time=TIMESTAMP,
    )

    monitoring.loki.query_range.assert_not_called()
    monitoring.factory.assert_not_called()


def test_detected_incident_collects_logs_and_persists(
    monitoring,
):
    snapshot = set_snapshot(
        monitoring,
        error_rate_percent=100.0,
    )

    log = make_log()

    monitoring.loki.query_range.return_value = [log]

    result = monitoring.cycle.run_once(
        evaluation_time=TIMESTAMP,
    )

    assert result.snapshot == snapshot
    assert result.detection.status == "incident"
    assert result.incident_ids == (monitoring.incident_id,)
    assert result.logs == (log,)
    assert result.log_evidence_status == "available"

    monitoring.collector.collect.assert_called_once_with(
        evaluation_time=TIMESTAMP,
    )

    monitoring.loki.query_range.assert_called_once_with(
        LOG_QUERY,
        start_ns=START_NS,
        end_ns=END_NS,
        limit=100,
        direction="backward",
    )

    monitoring.factory.assert_called_once_with()
    monitoring.session.execute.assert_called_once()
    monitoring.session.commit.assert_called_once_with()
    monitoring.session.rollback.assert_not_called()
    monitoring.session.close.assert_called_once_with()


def test_incident_persists_when_no_logs_exist(monitoring):
    set_snapshot(
        monitoring,
        error_rate_percent=100.0,
    )

    result = monitoring.cycle.run_once(
        evaluation_time=TIMESTAMP,
    )

    assert result.detection.status == "incident"
    assert result.incident_ids == (monitoring.incident_id,)
    assert result.logs == ()
    assert result.log_evidence_status == "no_data"

    monitoring.session.commit.assert_called_once_with()


def test_incident_persists_when_loki_query_fails(
    monitoring,
):
    set_snapshot(
        monitoring,
        error_rate_percent=100.0,
    )

    monitoring.loki.query_range.side_effect = LokiQueryError("Loki unavailable")

    result = monitoring.cycle.run_once(
        evaluation_time=TIMESTAMP,
    )

    assert result.detection.status == "incident"
    assert result.incident_ids == (monitoring.incident_id,)
    assert result.logs == ()
    assert result.log_evidence_status == "query_failed"

    monitoring.session.commit.assert_called_once_with()


def test_log_limit_indicates_possible_truncation(
    monitoring,
):
    set_snapshot(
        monitoring,
        error_rate_percent=100.0,
    )

    logs = [make_log(END_NS - (index + 1) * 1000) for index in range(100)]

    monitoring.loki.query_range.return_value = logs

    result = monitoring.cycle.run_once(
        evaluation_time=TIMESTAMP,
    )

    assert len(result.logs) == 100
    assert result.logs == tuple(logs)
    assert result.log_evidence_status == ("possibly_truncated")

    monitoring.session.commit.assert_called_once_with()


def test_simultaneous_incidents_share_one_transaction(
    monitoring,
):
    set_snapshot(
        monitoring,
        error_rate_percent=100.0,
        p95_latency_seconds=1.475,
    )

    first_id = uuid4()
    second_id = uuid4()

    first_result = Mock()
    first_result.scalar_one.return_value = first_id

    second_result = Mock()
    second_result.scalar_one.return_value = second_id

    monitoring.session.execute.side_effect = [
        first_result,
        second_result,
    ]

    result = monitoring.cycle.run_once(
        evaluation_time=TIMESTAMP,
    )

    assert result.detection.status == "incident"
    assert len(result.detection.findings) == 2
    assert result.incident_ids == (first_id, second_id)

    monitoring.loki.query_range.assert_called_once()
    monitoring.factory.assert_called_once()
    assert monitoring.session.execute.call_count == 2
    monitoring.session.commit.assert_called_once_with()
    monitoring.session.rollback.assert_not_called()
    monitoring.session.close.assert_called_once_with()


def test_database_write_failure_rolls_back(monitoring):
    set_snapshot(
        monitoring,
        error_rate_percent=100.0,
        p95_latency_seconds=1.475,
    )

    first_result = Mock()
    first_result.scalar_one.return_value = uuid4()

    monitoring.session.execute.side_effect = [
        first_result,
        RuntimeError("Database write failed"),
    ]

    with pytest.raises(
        RuntimeError,
        match="Database write failed",
    ):
        monitoring.cycle.run_once(
            evaluation_time=TIMESTAMP,
        )

    assert monitoring.session.execute.call_count == 2
    monitoring.session.commit.assert_not_called()
    monitoring.session.rollback.assert_called_once_with()
    monitoring.session.close.assert_called_once_with()


def test_database_commit_failure_rolls_back(monitoring):
    set_snapshot(
        monitoring,
        error_rate_percent=100.0,
    )

    monitoring.session.commit.side_effect = RuntimeError("Database commit failed")

    with pytest.raises(
        RuntimeError,
        match="Database commit failed",
    ):
        monitoring.cycle.run_once(
            evaluation_time=TIMESTAMP,
        )

    monitoring.session.commit.assert_called_once_with()
    monitoring.session.rollback.assert_called_once_with()
    monitoring.session.close.assert_called_once_with()


def test_unexpected_collector_failure_is_propagated(
    monitoring,
):
    monitoring.collector.collect.side_effect = RuntimeError(
        "Unexpected collection failure"
    )

    with pytest.raises(
        RuntimeError,
        match="Unexpected collection failure",
    ):
        monitoring.cycle.run_once(
            evaluation_time=TIMESTAMP,
        )

    monitoring.loki.query_range.assert_not_called()
    monitoring.factory.assert_not_called()


@pytest.mark.parametrize(
    "evaluation_time",
    [
        0.0,
        -1.0,
        float("nan"),
        float("inf"),
    ],
)
def test_invalid_evaluation_time_is_rejected(
    monitoring,
    evaluation_time,
):
    with pytest.raises(ValueError):
        monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

    monitoring.collector.collect.assert_not_called()
    monitoring.loki.query_range.assert_not_called()
    monitoring.factory.assert_not_called()


@pytest.mark.parametrize(
    "healthy_offsets, interrupted_at",
    [
        (
            [0, 15, 30, 45, 60],
            None,
        ),
        (
            [0, 15, 45, 60, 75, 90, 105],
            30,
        ),
        (
            [0, 15, 90, 105, 120, 135, 150],
            None,
        ),
    ],
    ids=[
        "continuous_healthy_window",
        "insufficient_evidence_restarts_window",
        "monitoring_gap_restarts_window",
    ],
)
def test_monitoring_resolves_incidents_after_sustained_health(
    monitoring,
    healthy_offsets,
    interrupted_at,
):
    offsets = list(healthy_offsets)

    if interrupted_at is not None:
        offsets.append(interrupted_at)

    offsets.sort()

    for offset in offsets[:-1]:
        evaluation_time = TIMESTAMP + offset

        if offset == interrupted_at:
            set_snapshot(
                monitoring,
                evaluation_time=evaluation_time,
                availability=None,
                request_rate=None,
                error_rate_percent=None,
                p95_latency_seconds=None,
            )
        else:
            set_snapshot(
                monitoring,
                evaluation_time=evaluation_time,
            )

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.incident_ids == ()
        assert result.resolution_candidate_since is None

    evaluation_time = TIMESTAMP + offsets[-1]

    set_snapshot(
        monitoring,
        evaluation_time=evaluation_time,
    )

    result = monitoring.cycle.run_once(
        evaluation_time=evaluation_time,
    )

    assert result.detection.status == "healthy"
    assert result.incident_ids == ()
    assert result.resolution_candidate_since == evaluation_time - 60

    monitoring.factory.assert_called_once_with()
    monitoring.session.commit.assert_called_once_with()
    monitoring.loki.query_range.assert_not_called()


@pytest.mark.parametrize(
    "interruption",
    [
        "duplicate_timestamp",
        "backward_timestamp",
        "stale_snapshot",
        "invalid_timestamp",
        "collector_failure",
        "recurring_incident",
    ],
)
def test_monitoring_restarts_resolution_window_after_interruption(
    monitoring,
    interruption,
):
    for offset in (0, 15, 30):
        evaluation_time = TIMESTAMP + offset

        set_snapshot(
            monitoring,
            evaluation_time=evaluation_time,
        )

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None

    if interruption == "duplicate_timestamp":
        evaluation_time = TIMESTAMP + 30

        set_snapshot(
            monitoring,
            evaluation_time=evaluation_time,
        )

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None

    elif interruption == "backward_timestamp":
        evaluation_time = TIMESTAMP + 25

        set_snapshot(
            monitoring,
            evaluation_time=evaluation_time,
        )

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None

    elif interruption == "stale_snapshot":
        set_snapshot(
            monitoring,
            evaluation_time=TIMESTAMP + 30,
        )

        result = monitoring.cycle.run_once(
            evaluation_time=TIMESTAMP + 40,
        )

        assert result.resolution_candidate_since is None

    elif interruption == "invalid_timestamp":
        with pytest.raises(ValueError):
            monitoring.cycle.run_once(
                evaluation_time=float("nan"),
            )

    elif interruption == "collector_failure":
        monitoring.collector.collect.side_effect = RuntimeError(
            "Unexpected collection failure"
        )

        with pytest.raises(
            RuntimeError,
            match="Unexpected collection failure",
        ):
            monitoring.cycle.run_once(
                evaluation_time=TIMESTAMP + 40,
            )

        monitoring.collector.collect.side_effect = None

    else:
        set_snapshot(
            monitoring,
            evaluation_time=TIMESTAMP + 40,
            error_rate_percent=100.0,
        )

        result = monitoring.cycle.run_once(
            evaluation_time=TIMESTAMP + 40,
        )

        assert result.detection.status == "incident"
        assert result.incident_ids == (monitoring.incident_id,)
        assert result.resolution_candidate_since is None

    for offset in (45, 60, 75, 90):
        evaluation_time = TIMESTAMP + offset

        set_snapshot(
            monitoring,
            evaluation_time=evaluation_time,
        )

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.detection.status == "healthy"
        assert result.resolution_candidate_since is None

    evaluation_time = TIMESTAMP + 105

    set_snapshot(
        monitoring,
        evaluation_time=evaluation_time,
    )

    result = monitoring.cycle.run_once(
        evaluation_time=evaluation_time,
    )

    assert result.resolution_candidate_since == TIMESTAMP + 45

    expected_transactions = 2 if interruption == "recurring_incident" else 1

    assert monitoring.factory.call_count == expected_transactions
    assert monitoring.session.commit.call_count == expected_transactions


@pytest.mark.parametrize(
    "interruption",
    [
        "insufficient_evidence",
        "collector_failure",
        "stale_snapshot",
    ],
)
def test_monitoring_preserves_timestamp_order_after_interruption(
    monitoring,
    interruption,
):
    for offset in (0, 15, 30):
        evaluation_time = TIMESTAMP + offset
        set_snapshot(monitoring, evaluation_time=evaluation_time)

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None

    evaluation_time = TIMESTAMP + 40

    if interruption == "collector_failure":
        monitoring.collector.collect.side_effect = RuntimeError("Collection failed")

        with pytest.raises(RuntimeError, match="Collection failed"):
            monitoring.cycle.run_once(
                evaluation_time=evaluation_time,
            )

        monitoring.collector.collect.side_effect = None

    else:
        if interruption == "insufficient_evidence":
            set_snapshot(
                monitoring,
                evaluation_time=evaluation_time,
                availability=None,
                request_rate=None,
                error_rate_percent=None,
                p95_latency_seconds=None,
            )
        else:
            set_snapshot(
                monitoring,
                evaluation_time=TIMESTAMP + 30,
            )

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None

    for offset in (35, 40, 45, 60, 75, 90):
        evaluation_time = TIMESTAMP + offset
        set_snapshot(monitoring, evaluation_time=evaluation_time)

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None

    evaluation_time = TIMESTAMP + 105
    set_snapshot(monitoring, evaluation_time=evaluation_time)

    result = monitoring.cycle.run_once(
        evaluation_time=evaluation_time,
    )

    assert result.resolution_candidate_since == TIMESTAMP + 45

    monitoring.factory.assert_called_once_with()
    monitoring.session.commit.assert_called_once_with()


@pytest.mark.parametrize(
    "interval_seconds, offsets, expected_start",
    [
        (
            5.0,
            [0, 5, 16, *range(21, 77, 5)],
            16,
        ),
        (
            10.0,
            [0, 10, 31, *range(41, 92, 10)],
            31,
        ),
        (
            15.0,
            [0, 15, 30, 45, 60],
            0,
        ),
        (
            60.0,
            [0, 60, 120, 180],
            None,
        ),
    ],
)
def test_monitoring_resolution_respects_configured_interval(
    monitoring,
    interval_seconds,
    offsets,
    expected_start,
):
    cycle = MonitoringCycle(
        metrics_collector=monitoring.collector,
        incident_detector=IncidentDetector(),
        loki_client=monitoring.loki,
        session_factory=monitoring.factory,
        interval_seconds=interval_seconds,
    )

    for offset in offsets[:-1]:
        evaluation_time = TIMESTAMP + offset
        set_snapshot(monitoring, evaluation_time=evaluation_time)

        result = cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None

    evaluation_time = TIMESTAMP + offsets[-1]
    set_snapshot(monitoring, evaluation_time=evaluation_time)

    result = cycle.run_once(
        evaluation_time=evaluation_time,
    )

    assert result.resolution_candidate_since == (
        None if expected_start is None else TIMESTAMP + expected_start
    )

    expected_transactions = 0 if expected_start is None else 1

    assert monitoring.factory.call_count == expected_transactions
    assert monitoring.session.commit.call_count == expected_transactions


@pytest.mark.parametrize(
    "interval_seconds",
    [
        True,
        "15",
        None,
        0.0,
        -1.0,
        301.0,
        float("nan"),
        float("inf"),
    ],
)
def test_monitoring_rejects_invalid_resolution_interval(
    monitoring,
    interval_seconds,
):
    with pytest.raises(
        ValueError,
        match="Invalid monitoring interval",
    ):
        MonitoringCycle(
            metrics_collector=monitoring.collector,
            incident_detector=IncidentDetector(),
            loki_client=monitoring.loki,
            session_factory=monitoring.factory,
            interval_seconds=interval_seconds,
        )


@pytest.mark.parametrize(
    "outcome",
    [
        "no_candidates",
        "protected_candidate",
        "resolved_candidate",
    ],
)
def test_monitoring_persists_eligible_incident_resolutions(
    monitoring,
    outcome,
):
    incident_id = uuid4()

    selection = Mock()
    selection.scalars.return_value.all.return_value = (
        [] if outcome == "no_candidates" else [incident_id]
    )

    update = Mock()
    update.scalars.return_value.all.return_value = (
        [incident_id] if outcome == "resolved_candidate" else []
    )

    monitoring.session.execute.side_effect = [
        selection,
        update,
    ]

    for offset in (0, 15, 30, 45):
        evaluation_time = TIMESTAMP + offset

        set_snapshot(
            monitoring,
            evaluation_time=evaluation_time,
        )

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolved_incident_ids == ()

        monitoring.factory.assert_not_called()

    evaluation_time = TIMESTAMP + 60

    set_snapshot(
        monitoring,
        evaluation_time=evaluation_time,
    )

    result = monitoring.cycle.run_once(
        evaluation_time=evaluation_time,
    )

    assert result.detection.status == "healthy"
    assert result.incident_ids == ()
    assert result.resolution_candidate_since == TIMESTAMP

    expected_ids = (incident_id,) if outcome == "resolved_candidate" else ()

    assert result.resolved_incident_ids == expected_ids

    assert monitoring.session.execute.call_count == (
        1 if outcome == "no_candidates" else 2
    )

    monitoring.factory.assert_called_once_with()
    monitoring.session.commit.assert_called_once_with()
    monitoring.session.rollback.assert_not_called()
    monitoring.session.close.assert_called_once_with()
    monitoring.loki.query_range.assert_not_called()


@pytest.mark.parametrize(
    "failure_stage",
    [
        "selection",
        "update",
        "commit",
    ],
)
def test_monitoring_resolution_failure_rolls_back(
    monitoring,
    failure_stage,
):
    incident_id = uuid4()

    selection = Mock()
    selection.scalars.return_value.all.return_value = [incident_id]

    update = Mock()
    update.scalars.return_value.all.return_value = [incident_id]

    error = RuntimeError("Incident resolution failed")

    if failure_stage == "selection":
        monitoring.session.execute.side_effect = error

    elif failure_stage == "update":
        monitoring.session.execute.side_effect = [
            selection,
            error,
        ]

    else:
        monitoring.session.execute.side_effect = [
            selection,
            update,
        ]

        monitoring.session.commit.side_effect = error

    for offset in (0, 15, 30, 45):
        evaluation_time = TIMESTAMP + offset
        set_snapshot(monitoring, evaluation_time=evaluation_time)

        monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        monitoring.factory.assert_not_called()

    evaluation_time = TIMESTAMP + 60
    set_snapshot(monitoring, evaluation_time=evaluation_time)

    with pytest.raises(
        RuntimeError,
        match="Incident resolution failed",
    ):
        monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

    monitoring.session.rollback.assert_called_once_with()
    monitoring.session.close.assert_called_once_with()

    if failure_stage == "commit":
        monitoring.session.commit.assert_called_once_with()
    else:
        monitoring.session.commit.assert_not_called()

    monitoring.session.execute.side_effect = None
    monitoring.session.commit.side_effect = None

    monitoring.factory.reset_mock()
    monitoring.session.reset_mock()

    for offset in (75, 90, 105, 120):
        evaluation_time = TIMESTAMP + offset
        set_snapshot(monitoring, evaluation_time=evaluation_time)

        result = monitoring.cycle.run_once(
            evaluation_time=evaluation_time,
        )

        assert result.resolution_candidate_since is None
        assert result.resolved_incident_ids == ()

        monitoring.factory.assert_not_called()

    evaluation_time = TIMESTAMP + 135
    set_snapshot(monitoring, evaluation_time=evaluation_time)

    result = monitoring.cycle.run_once(
        evaluation_time=evaluation_time,
    )

    assert result.resolution_candidate_since == TIMESTAMP + 75

    monitoring.factory.assert_called_once_with()
    monitoring.session.commit.assert_called_once_with()
