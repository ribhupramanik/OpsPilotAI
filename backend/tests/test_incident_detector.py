from dataclasses import replace

import pytest

from app.incidents.detector import (
    DetectionResult,
    IncidentCandidate,
    IncidentDetector,
)
from app.observability.metrics import OperationalMetricsSnapshot

TIMESTAMP = 1796190895.0


def make_snapshot(**overrides):
    snapshot = OperationalMetricsSnapshot(
        service_name="demo-api",
        evaluation_time=TIMESTAMP,
        availability=1.0,
        request_rate=4.8,
        error_rate_percent=0.0,
        p95_latency_seconds=0.0047,
        unavailable={},
    )

    return replace(snapshot, **overrides)


def detect(**overrides):
    return IncidentDetector().detect(make_snapshot(**overrides))


def test_normal_operation_is_classified_as_healthy():
    result = detect()

    assert isinstance(result, DetectionResult)
    assert result.service_name == "demo-api"
    assert result.evaluation_time == TIMESTAMP
    assert result.status == "healthy"
    assert result.findings == ()
    assert result.unavailable_metrics == ()
    assert result.traffic_sufficient is True


def test_unavailable_target_creates_critical_incident():
    result = detect(
        availability=0.0,
        request_rate=None,
        error_rate_percent=None,
        p95_latency_seconds=None,
    )

    assert result.status == "incident"
    assert len(result.findings) == 1

    finding = result.findings[0]

    assert isinstance(finding, IncidentCandidate)
    assert finding.kind == "target_unavailable"
    assert finding.severity == "critical"
    assert finding.metric == "availability"
    assert finding.observed_value == 0.0
    assert finding.threshold == 0.0


def test_target_unavailability_takes_precedence():
    result = detect(
        availability=0.0,
        error_rate_percent=100.0,
        p95_latency_seconds=2.0,
    )

    assert result.status == "incident"

    assert [finding.kind for finding in result.findings] == ["target_unavailable"]


@pytest.mark.parametrize(
    "value, expected_severity, expected_threshold",
    [
        (9.99, None, None),
        (10.0, "high", 10.0),
        (49.99, "high", 10.0),
        (50.0, "critical", 50.0),
        (100.0, "critical", 50.0),
    ],
)
def test_error_rate_detection_thresholds(
    value,
    expected_severity,
    expected_threshold,
):
    result = detect(error_rate_percent=value)

    if expected_severity is None:
        assert result.status == "healthy"
        assert result.findings == ()
        return

    assert result.status == "incident"
    assert len(result.findings) == 1

    finding = result.findings[0]

    assert finding.kind == "elevated_error_rate"
    assert finding.severity == expected_severity
    assert finding.metric == "error_rate_percent"
    assert finding.observed_value == value
    assert finding.threshold == expected_threshold


@pytest.mark.parametrize(
    "value, expected_severity, expected_threshold",
    [
        (0.499, None, None),
        (0.5, "high", 0.5),
        (0.999, "high", 0.5),
        (1.0, "critical", 1.0),
    ],
)
def test_latency_detection_thresholds(
    value,
    expected_severity,
    expected_threshold,
):
    result = detect(p95_latency_seconds=value)

    if expected_severity is None:
        assert result.status == "healthy"
        assert result.findings == ()
        return

    assert result.status == "incident"
    assert len(result.findings) == 1

    finding = result.findings[0]

    assert finding.kind == "high_latency"
    assert finding.severity == expected_severity
    assert finding.metric == "p95_latency_seconds"
    assert finding.observed_value == value
    assert finding.threshold == expected_threshold


def test_simultaneous_anomalies_are_preserved():
    result = detect(
        error_rate_percent=100.0,
        p95_latency_seconds=1.475,
    )

    assert result.status == "incident"

    assert [(finding.kind, finding.severity) for finding in result.findings] == [
        ("elevated_error_rate", "critical"),
        ("high_latency", "critical"),
    ]


@pytest.mark.parametrize(
    "request_rate",
    [0.0, 0.19, None],
)
def test_insufficient_traffic_prevents_processing_incidents(
    request_rate,
):
    result = detect(
        request_rate=request_rate,
        error_rate_percent=100.0,
        p95_latency_seconds=2.0,
    )

    assert result.status == "insufficient_evidence"
    assert result.findings == ()
    assert result.traffic_sufficient is False


def test_minimum_traffic_boundary_is_inclusive():
    result = detect(
        request_rate=0.2,
        error_rate_percent=10.0,
    )

    assert result.traffic_sufficient is True
    assert result.status == "incident"
    assert len(result.findings) == 1


@pytest.mark.parametrize(
    "field",
    [
        "availability",
        "error_rate_percent",
        "p95_latency_seconds",
    ],
)
def test_missing_measurements_prevent_healthy_classification(
    field,
):
    result = detect(
        **{field: None},
    )

    assert result.status == "insufficient_evidence"
    assert result.findings == ()
    assert result.unavailable_metrics == (field,)


def test_error_incident_survives_missing_latency_evidence():
    result = detect(
        error_rate_percent=100.0,
        p95_latency_seconds=None,
    )

    assert result.status == "incident"
    assert len(result.findings) == 1
    assert result.findings[0].kind == "elevated_error_rate"
    assert result.unavailable_metrics == ("p95_latency_seconds",)


def test_latency_incident_survives_missing_availability():
    result = detect(
        availability=None,
        p95_latency_seconds=1.475,
    )

    assert result.status == "incident"
    assert len(result.findings) == 1
    assert result.findings[0].kind == "high_latency"
    assert result.unavailable_metrics == ("availability",)


def test_complete_evidence_failure_is_not_healthy():
    result = detect(
        availability=None,
        request_rate=None,
        error_rate_percent=None,
        p95_latency_seconds=None,
    )

    assert result.status == "insufficient_evidence"
    assert result.findings == ()
    assert result.traffic_sufficient is False

    assert result.unavailable_metrics == (
        "availability",
        "request_rate",
        "error_rate_percent",
        "p95_latency_seconds",
    )
