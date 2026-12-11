from dataclasses import replace
from threading import Event
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.incidents.detector import IncidentDetector
from app.monitoring.cycle import (
    MonitoringCycle,
    MonitoringResult,
)
from app.monitoring.runner import MonitoringRunner
from app.observability.metrics import OperationalMetricsSnapshot

TIMESTAMP = 1796190895.0


@pytest.fixture
def cycle():
    snapshot = OperationalMetricsSnapshot(
        service_name="demo-api",
        evaluation_time=TIMESTAMP,
        availability=1.0,
        request_rate=4.8,
        error_rate_percent=0.0,
        p95_latency_seconds=0.0047,
        unavailable={},
    )

    result = MonitoringResult(
        snapshot=snapshot,
        detection=IncidentDetector().detect(snapshot),
        incident_ids=(),
        logs=(),
        log_evidence_status="not_requested",
    )

    monitoring_cycle = Mock(spec=MonitoringCycle)

    monitoring_cycle.run_once.return_value = result

    return monitoring_cycle


@pytest.fixture
def stop_event():
    event = Mock(spec=Event)

    event.is_set.return_value = False
    event.wait.return_value = True

    return event


def test_runner_executes_cycle_immediately(
    cycle,
    stop_event,
):
    clock = Mock(return_value=TIMESTAMP)

    runner = MonitoringRunner(
        cycle=cycle,
        clock=clock,
    )

    runner.run_forever(stop_event)

    cycle.run_once.assert_called_once_with(
        evaluation_time=TIMESTAMP,
    )

    clock.assert_called_once_with()

    stop_event.wait.assert_called_once_with(15.0)


def test_runner_repeats_cycles_with_fresh_timestamps(
    cycle,
    stop_event,
):
    clock = Mock(
        side_effect=[
            TIMESTAMP,
            TIMESTAMP + 17,
            TIMESTAMP + 35,
        ]
    )

    stop_event.wait.side_effect = [
        False,
        False,
        True,
    ]

    runner = MonitoringRunner(
        cycle=cycle,
        interval_seconds=15.0,
        clock=clock,
    )

    runner.run_forever(stop_event)

    assert [
        call.kwargs["evaluation_time"] for call in cycle.run_once.call_args_list
    ] == [
        TIMESTAMP,
        TIMESTAMP + 17,
        TIMESTAMP + 35,
    ]

    assert stop_event.wait.call_count == 3

    assert all(call.args == (15.0,) for call in stop_event.wait.call_args_list)


def test_preexisting_stop_request_skips_monitoring(
    cycle,
    stop_event,
):
    stop_event.is_set.return_value = True

    clock = Mock()

    runner = MonitoringRunner(
        cycle=cycle,
        clock=clock,
    )

    runner.run_forever(stop_event)

    cycle.run_once.assert_not_called()
    clock.assert_not_called()
    stop_event.wait.assert_not_called()


def test_configured_interval_is_used(
    cycle,
    stop_event,
):
    runner = MonitoringRunner(
        cycle=cycle,
        interval_seconds=30.0,
        clock=Mock(return_value=TIMESTAMP),
    )

    runner.run_forever(stop_event)

    stop_event.wait.assert_called_once_with(30.0)


def test_database_failure_does_not_stop_monitoring(
    cycle,
    stop_event,
):
    successful_result = cycle.run_once.return_value

    cycle.run_once.side_effect = [
        SQLAlchemyError("Database temporarily unavailable"),
        successful_result,
    ]

    stop_event.wait.side_effect = [
        False,
        True,
    ]

    clock = Mock(
        side_effect=[
            TIMESTAMP,
            TIMESTAMP + 15,
        ]
    )

    runner = MonitoringRunner(
        cycle=cycle,
        clock=clock,
    )

    with patch("app.monitoring.runner.logger") as logger:
        runner.run_forever(stop_event)

    assert cycle.run_once.call_count == 2
    assert stop_event.wait.call_count == 2

    logger.warning.assert_called_once()
    logger.info.assert_called_once()


def test_unexpected_failure_is_propagated(
    cycle,
    stop_event,
):
    cycle.run_once.side_effect = RuntimeError("Unexpected monitoring failure")

    runner = MonitoringRunner(
        cycle=cycle,
        clock=Mock(return_value=TIMESTAMP),
    )

    with pytest.raises(
        RuntimeError,
        match="Unexpected monitoring failure",
    ):
        runner.run_forever(stop_event)

    cycle.run_once.assert_called_once()
    stop_event.wait.assert_not_called()


def test_successful_cycle_is_logged(
    cycle,
    stop_event,
):
    runner = MonitoringRunner(
        cycle=cycle,
        clock=Mock(return_value=TIMESTAMP),
    )

    with patch("app.monitoring.runner.logger") as logger:
        runner.run_forever(stop_event)

    logger.info.assert_called_once()
    logger.warning.assert_not_called()

    assert (
        logger.info.call_args.kwargs["extra"]["event"] == "monitoring_cycle_completed"
    )


def test_database_failure_log_excludes_exception_details(
    cycle,
    stop_event,
):
    sensitive_value = "sensitive-database-credentials"

    cycle.run_once.side_effect = SQLAlchemyError(sensitive_value)

    runner = MonitoringRunner(
        cycle=cycle,
        clock=Mock(return_value=TIMESTAMP),
    )

    with patch("app.monitoring.runner.logger") as logger:
        runner.run_forever(stop_event)

    logger.warning.assert_called_once()

    assert (
        logger.warning.call_args.kwargs["extra"]["event"] == "monitoring_cycle_failed"
    )

    assert sensitive_value not in str(logger.warning.call_args)

    assert not logger.warning.call_args.kwargs.get("exc_info")


@pytest.mark.parametrize(
    "interval",
    [
        0.0,
        -1.0,
        0.5,
        301.0,
        float("nan"),
        float("inf"),
        True,
    ],
)
def test_invalid_monitoring_intervals_are_rejected(
    cycle,
    interval,
):
    with pytest.raises(ValueError):
        MonitoringRunner(
            cycle=cycle,
            interval_seconds=interval,
        )

    cycle.run_once.assert_not_called()


@pytest.mark.parametrize(
    "interval",
    [1.0, 300.0],
)
def test_monitoring_interval_boundaries_are_supported(
    cycle,
    stop_event,
    interval,
):
    runner = MonitoringRunner(
        cycle=cycle,
        interval_seconds=interval,
        clock=Mock(return_value=TIMESTAMP),
    )

    runner.run_forever(stop_event)

    stop_event.wait.assert_called_once_with(interval)


def test_stop_requested_during_cycle_prevents_next_cycle(
    cycle,
):
    stop_event = Event()

    successful_result = cycle.run_once.return_value

    def run_and_stop(**kwargs):
        stop_event.set()

        return successful_result

    cycle.run_once.side_effect = run_and_stop

    runner = MonitoringRunner(
        cycle=cycle,
        clock=Mock(return_value=TIMESTAMP),
    )

    runner.run_forever(stop_event)

    cycle.run_once.assert_called_once()

    assert stop_event.is_set()


@pytest.mark.parametrize("resolved_count", [0, 2])
def test_runner_logs_committed_incident_resolutions(
    cycle,
    stop_event,
    resolved_count,
):
    resolved_ids = tuple(uuid4() for _ in range(resolved_count))

    cycle.run_once.return_value = replace(
        cycle.run_once.return_value,
        resolved_incident_ids=resolved_ids,
    )

    runner = MonitoringRunner(
        cycle=cycle,
        clock=Mock(return_value=TIMESTAMP),
    )

    with patch("app.monitoring.runner.logger") as logger:
        runner.run_forever(stop_event)

    logger.info.assert_called_once()
    logger.warning.assert_not_called()

    message, *arguments = logger.info.call_args.args
    formatted_message = message % tuple(arguments)

    assert f"resolved={resolved_count}" in formatted_message

    for incident_id in resolved_ids:
        assert str(incident_id) in formatted_message

    assert (
        logger.info.call_args.kwargs["extra"]["event"] == "monitoring_cycle_completed"
    )
