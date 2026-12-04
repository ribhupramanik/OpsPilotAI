from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.observability.metrics import (
    MetricsCollector,
    OperationalMetricsSnapshot,
)
from app.observability.prometheus import (
    PrometheusClient,
    PrometheusQueryError,
    PrometheusSample,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import FaultState
from app.remediation.reset_evidence import (
    ResetEvidence,
    collect_reset_evidence,
    validate_reset_evidence_freshness,
)

EVALUATION_TIME = datetime(2026, 12, 4, 7, 0, tzinfo=UTC)

SCRAPED_AT = EVALUATION_TIME - timedelta(seconds=5)

UP_TIMESTAMP_QUERY = 'timestamp(up{job="demo-api"})'

REQUEST_TIMESTAMP_QUERY = 'timestamp(opspilot_demo_http_requests_total{job="demo-api"})'

LATENCY_TIMESTAMP_QUERY = (
    'timestamp(opspilot_demo_http_request_duration_seconds_bucket{job="demo-api"})'
)

REQUEST_COUNT_QUERY = (
    'count_over_time(opspilot_demo_http_requests_total{job="demo-api"}[1m])'
)

LATENCY_COUNT_QUERY = (
    "count_over_time(opspilot_demo_http_request_duration_seconds_bucket"
    '{job="demo-api"}[1m])'
)

TARGET_LABELS = {
    "job": "demo-api",
    "instance": "demo-api:8000",
}


@pytest.fixture
def authorized_fault():
    return FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="dependency_failure",
        changed_at=(EVALUATION_TIME - timedelta(minutes=2)),
    )


@pytest.fixture
def metric_snapshot():
    return OperationalMetricsSnapshot(
        service_name="demo-api",
        evaluation_time=EVALUATION_TIME.timestamp(),
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=100.0,
        p95_latency_seconds=0.25,
        unavailable={},
    )


@pytest.fixture
def metrics_collector(metric_snapshot):
    collector = Mock(spec=MetricsCollector)
    collector.collect.return_value = metric_snapshot

    return collector


def make_sample(
    labels,
    value,
    timestamp=None,
):
    return PrometheusSample(
        labels=dict(labels),
        timestamp=(EVALUATION_TIME.timestamp() if timestamp is None else timestamp),
        value=value,
    )


@pytest.fixture
def query_results():
    request_labels = [
        {
            **TARGET_LABELS,
            "status": status,
        }
        for status in ("200", "503")
    ]

    latency_labels = [
        {
            **TARGET_LABELS,
            "le": boundary,
        }
        for boundary in ("0.5", "+Inf")
    ]

    return {
        UP_TIMESTAMP_QUERY: [
            make_sample(
                TARGET_LABELS,
                SCRAPED_AT.timestamp(),
            )
        ],
        REQUEST_TIMESTAMP_QUERY: [
            make_sample(
                labels,
                SCRAPED_AT.timestamp(),
            )
            for labels in request_labels
        ],
        LATENCY_TIMESTAMP_QUERY: [
            make_sample(
                labels,
                SCRAPED_AT.timestamp(),
            )
            for labels in latency_labels
        ],
        REQUEST_COUNT_QUERY: [make_sample(labels, 12.0) for labels in request_labels],
        LATENCY_COUNT_QUERY: [make_sample(labels, 12.0) for labels in latency_labels],
    }


@pytest.fixture
def prometheus_client(query_results):
    client = Mock(spec=PrometheusClient)

    def query_instant(query, *, evaluation_time):
        assert evaluation_time == EVALUATION_TIME.timestamp()

        return query_results[query]

    client.query_instant.side_effect = query_instant

    return client


@pytest.fixture
def evidence_inputs(
    authorized_fault,
    metrics_collector,
    prometheus_client,
):
    return {
        "authorized_fault": authorized_fault,
        "metrics_collector": metrics_collector,
        "prometheus_client": prometheus_client,
        "evaluation_time": EVALUATION_TIME,
    }


@pytest.mark.parametrize(
    ("mode", "error_rate", "latency"),
    [
        ("dependency_failure", 100.0, 0.25),
        ("error_rate", 10.0, 0.25),
        ("high_latency", 0.0, 0.5),
    ],
)
def test_collect_reset_evidence_accepts_compatible_failure(
    evidence_inputs,
    metric_snapshot,
    query_results,
    mode,
    error_rate,
    latency,
):
    fault = evidence_inputs["authorized_fault"].model_copy(
        update={"mode": mode},
    )

    evidence_inputs["authorized_fault"] = fault

    collector = evidence_inputs["metrics_collector"]

    collector.collect.return_value = replace(
        metric_snapshot,
        error_rate_percent=error_rate,
        p95_latency_seconds=latency,
    )

    evidence = collect_reset_evidence(**evidence_inputs)

    assert isinstance(evidence, ResetEvidence)

    assert evidence.fault == fault

    assert evidence.evaluation_time == EVALUATION_TIME
    assert evidence.scraped_at == SCRAPED_AT

    assert evidence.availability == 1.0
    assert evidence.request_rate == 5.0
    assert evidence.error_rate_percent == error_rate
    assert evidence.p95_latency_seconds == latency

    calls = evidence_inputs["prometheus_client"].query_instant.call_args_list

    assert len(calls) == len(query_results)

    assert {call.args[0] for call in calls} == set(query_results)

    collector.collect.assert_called_once_with(
        evaluation_time=EVALUATION_TIME.timestamp(),
    )


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        ("normal", "fault_not_active"),
        ("recent_fault", "fault_window_incomplete"),
        ("future_fault", "fault_window_incomplete"),
        ("invalid_fault", "invalid_fault_state"),
        ("naive_timestamp", "invalid_evidence_timestamp"),
    ],
)
def test_collect_reset_evidence_rejects_invalid_fault_window(
    evidence_inputs,
    scenario,
    error_code,
):
    fault = evidence_inputs["authorized_fault"]

    if scenario == "normal":
        fault = fault.model_copy(
            update={"mode": "normal"},
        )

    elif scenario == "recent_fault":
        fault = fault.model_copy(
            update={
                "changed_at": (EVALUATION_TIME - timedelta(seconds=74)),
            },
        )

    elif scenario == "future_fault":
        fault = fault.model_copy(
            update={
                "changed_at": (EVALUATION_TIME + timedelta(seconds=1)),
            },
        )

    elif scenario == "invalid_fault":
        fault = fault.model_copy(
            update={"generation": True},
        )

    else:
        evidence_inputs["evaluation_time"] = EVALUATION_TIME.replace(tzinfo=None)

    evidence_inputs["authorized_fault"] = fault

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == error_code

    evidence_inputs["prometheus_client"].query_instant.assert_not_called()

    evidence_inputs["metrics_collector"].collect.assert_not_called()


def test_collect_reset_evidence_handles_prometheus_failure(
    evidence_inputs,
):
    evidence_inputs[
        "prometheus_client"
    ].query_instant.side_effect = PrometheusQueryError(
        "Sensitive Prometheus connection details"
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == "scrape_query_failed"

    assert "Sensitive" not in str(captured.value)

    evidence_inputs["metrics_collector"].collect.assert_not_called()


@pytest.mark.parametrize(
    "query",
    [
        UP_TIMESTAMP_QUERY,
        REQUEST_TIMESTAMP_QUERY,
        LATENCY_TIMESTAMP_QUERY,
        REQUEST_COUNT_QUERY,
        LATENCY_COUNT_QUERY,
    ],
)
def test_collect_reset_evidence_rejects_missing_series(
    evidence_inputs,
    query_results,
    query,
):
    query_results[query] = []

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == "scrape_evidence_missing"

    evidence_inputs["metrics_collector"].collect.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        ("stale_scrape", "scrape_not_fresh"),
        ("future_scrape", "scrape_not_fresh"),
        ("missing_timestamp", "invalid_scrape_evidence"),
        ("nonfinite_timestamp", "invalid_scrape_evidence"),
        ("boolean_timestamp", "invalid_scrape_evidence"),
        ("wrong_evaluation_time", "invalid_scrape_evidence"),
        ("wrong_job", "scrape_target_mismatch"),
        ("missing_instance", "scrape_target_mismatch"),
        ("multiple_targets", "scrape_target_mismatch"),
        ("different_instance", "scrape_target_mismatch"),
        ("different_scrape", "scrape_timestamp_mismatch"),
    ],
)
def test_collect_reset_evidence_rejects_unreliable_scrape(
    evidence_inputs,
    query_results,
    scenario,
    error_code,
):
    up = query_results[UP_TIMESTAMP_QUERY][0]

    if scenario == "stale_scrape":
        query_results[UP_TIMESTAMP_QUERY] = [
            replace(
                up,
                value=(EVALUATION_TIME - timedelta(seconds=16)).timestamp(),
            )
        ]

    elif scenario == "future_scrape":
        query_results[UP_TIMESTAMP_QUERY] = [
            replace(
                up,
                value=(EVALUATION_TIME + timedelta(seconds=1)).timestamp(),
            )
        ]

    elif scenario == "missing_timestamp":
        query_results[UP_TIMESTAMP_QUERY] = [replace(up, value=None)]

    elif scenario == "nonfinite_timestamp":
        query_results[UP_TIMESTAMP_QUERY] = [replace(up, value=float("nan"))]

    elif scenario == "boolean_timestamp":
        query_results[UP_TIMESTAMP_QUERY] = [replace(up, value=True)]

    elif scenario == "wrong_evaluation_time":
        query_results[UP_TIMESTAMP_QUERY] = [replace(up, timestamp=1.0)]

    elif scenario == "wrong_job":
        query_results[UP_TIMESTAMP_QUERY] = [
            replace(
                up,
                labels={
                    **TARGET_LABELS,
                    "job": "production-api",
                },
            )
        ]

    elif scenario == "missing_instance":
        query_results[UP_TIMESTAMP_QUERY] = [
            replace(
                up,
                labels={"job": "demo-api"},
            )
        ]

    elif scenario == "multiple_targets":
        query_results[UP_TIMESTAMP_QUERY].append(
            replace(
                up,
                labels={
                    **TARGET_LABELS,
                    "instance": "another-instance",
                },
            )
        )

    elif scenario == "different_instance":
        sample = query_results[REQUEST_TIMESTAMP_QUERY][0]

        query_results[REQUEST_TIMESTAMP_QUERY][0] = replace(
            sample,
            labels={
                **sample.labels,
                "instance": "another-instance",
            },
        )

    else:
        sample = query_results[LATENCY_TIMESTAMP_QUERY][0]

        query_results[LATENCY_TIMESTAMP_QUERY][0] = replace(
            sample,
            value=(SCRAPED_AT - timedelta(seconds=5)).timestamp(),
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == error_code

    evidence_inputs["metrics_collector"].collect.assert_not_called()


@pytest.mark.parametrize(
    "scenario",
    [
        "insufficient_samples",
        "missing_series",
        "unexpected_series",
        "fractional_count",
        "nonfinite_count",
    ],
)
def test_collect_reset_evidence_rejects_incomplete_metric_window(
    evidence_inputs,
    query_results,
    scenario,
):
    samples = query_results[REQUEST_COUNT_QUERY]

    if scenario == "insufficient_samples":
        samples[0] = replace(
            samples[0],
            value=7.0,
        )

    elif scenario == "missing_series":
        samples.pop()

    elif scenario == "unexpected_series":
        samples.append(
            make_sample(
                {
                    **TARGET_LABELS,
                    "status": "404",
                },
                12.0,
            )
        )

    elif scenario == "fractional_count":
        samples[0] = replace(
            samples[0],
            value=8.5,
        )

    else:
        samples[0] = replace(
            samples[0],
            value=float("inf"),
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == "metric_window_incomplete"

    evidence_inputs["metrics_collector"].collect.assert_not_called()


@pytest.mark.parametrize(
    ("overrides", "error_code"),
    [
        (
            {
                "error_rate_percent": None,
                "unavailable": {
                    "error_rate_percent": "no_data",
                },
            },
            "reset_metrics_unavailable",
        ),
        (
            {"error_rate_percent": float("nan")},
            "reset_metrics_unavailable",
        ),
        (
            {"service_name": "another-api"},
            "reset_metrics_unavailable",
        ),
        (
            {"evaluation_time": 1.0},
            "reset_metrics_unavailable",
        ),
        (
            {"availability": 0.0},
            "target_not_available",
        ),
        (
            {"request_rate": 0.0},
            "insufficient_workload_traffic",
        ),
        (
            {"request_rate": 0.19},
            "insufficient_workload_traffic",
        ),
        (
            {"error_rate_percent": 0.0},
            "fault_not_confirmed",
        ),
        (
            {"error_rate_percent": 9.99},
            "fault_not_confirmed",
        ),
    ],
)
def test_collect_reset_evidence_rejects_unsafe_measurements(
    evidence_inputs,
    metric_snapshot,
    overrides,
    error_code,
):
    evidence_inputs["metrics_collector"].collect.return_value = replace(
        metric_snapshot,
        **overrides,
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == error_code


def test_collect_reset_evidence_rejects_unconfirmed_latency_fault(
    evidence_inputs,
    metric_snapshot,
):
    fault = evidence_inputs["authorized_fault"]

    evidence_inputs["authorized_fault"] = fault.model_copy(
        update={"mode": "high_latency"},
    )

    evidence_inputs["metrics_collector"].collect.return_value = replace(
        metric_snapshot,
        error_rate_percent=100.0,
        p95_latency_seconds=0.49,
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == "fault_not_confirmed"


def test_collect_reset_evidence_accepts_minimum_sample_and_traffic_boundaries(
    evidence_inputs,
    metric_snapshot,
    query_results,
):
    fault = evidence_inputs["authorized_fault"]

    evidence_inputs["authorized_fault"] = fault.model_copy(
        update={
            "changed_at": (EVALUATION_TIME - timedelta(seconds=75)),
        },
    )

    for query in (
        REQUEST_COUNT_QUERY,
        LATENCY_COUNT_QUERY,
    ):
        query_results[query] = [
            replace(sample, value=8.0) for sample in query_results[query]
        ]

    evidence_inputs["metrics_collector"].collect.return_value = replace(
        metric_snapshot,
        request_rate=0.2,
    )

    evidence = collect_reset_evidence(**evidence_inputs)

    assert evidence.request_rate == 0.2


@pytest.mark.parametrize(
    "elapsed_seconds",
    [0, 5, 10],
)
def test_reset_evidence_remains_fresh_before_dispatch(
    evidence_inputs,
    elapsed_seconds,
):
    evidence = collect_reset_evidence(**evidence_inputs)

    validate_reset_evidence_freshness(
        evidence,
        evaluation_time=(EVALUATION_TIME + timedelta(seconds=elapsed_seconds)),
    )


@pytest.mark.parametrize(
    ("evaluation_time", "error_code"),
    [
        (
            EVALUATION_TIME + timedelta(seconds=11),
            "reset_evidence_expired",
        ),
        (
            EVALUATION_TIME - timedelta(seconds=1),
            "invalid_evidence_timestamp",
        ),
        (
            EVALUATION_TIME.replace(tzinfo=None),
            "invalid_evidence_timestamp",
        ),
    ],
)
def test_reset_evidence_rejects_expired_or_invalid_dispatch_time(
    evidence_inputs,
    evaluation_time,
    error_code,
):
    evidence = collect_reset_evidence(**evidence_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_reset_evidence_freshness(
            evidence,
            evaluation_time=evaluation_time,
        )

    assert captured.value.code == error_code


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        (
            "duplicate_timestamp_series",
            "invalid_scrape_evidence",
        ),
        (
            "duplicate_count_series",
            "metric_window_incomplete",
        ),
        (
            "boolean_sample_count",
            "metric_window_incomplete",
        ),
        (
            "invalid_availability",
            "reset_metrics_unavailable",
        ),
        (
            "negative_latency",
            "reset_metrics_unavailable",
        ),
        (
            "excessive_error_rate",
            "reset_metrics_unavailable",
        ),
        (
            "boolean_request_rate",
            "reset_metrics_unavailable",
        ),
        (
            "inconsistent_unavailable_metadata",
            "reset_metrics_unavailable",
        ),
    ],
)
def test_reset_evidence_rejects_inconsistent_metric_data(
    evidence_inputs,
    query_results,
    metric_snapshot,
    scenario,
    error_code,
):
    collector = evidence_inputs["metrics_collector"]

    if scenario == "duplicate_timestamp_series":
        samples = query_results[REQUEST_TIMESTAMP_QUERY]
        samples.append(samples[0])

    elif scenario == "duplicate_count_series":
        samples = query_results[REQUEST_COUNT_QUERY]
        samples.append(samples[0])

    elif scenario == "boolean_sample_count":
        samples = query_results[REQUEST_COUNT_QUERY]

        samples[0] = replace(
            samples[0],
            value=True,
        )

    elif scenario == "invalid_availability":
        collector.collect.return_value = replace(
            metric_snapshot,
            availability=2.0,
        )

    elif scenario == "negative_latency":
        collector.collect.return_value = replace(
            metric_snapshot,
            p95_latency_seconds=-0.5,
        )

    elif scenario == "excessive_error_rate":
        collector.collect.return_value = replace(
            metric_snapshot,
            error_rate_percent=101.0,
        )

    elif scenario == "boolean_request_rate":
        collector.collect.return_value = replace(
            metric_snapshot,
            request_rate=True,
        )

    else:
        collector.collect.return_value = replace(
            metric_snapshot,
            unavailable={
                "error_rate_percent": "query_failed",
            },
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_reset_evidence(**evidence_inputs)

    assert captured.value.code == error_code


def test_reset_evidence_normalizes_query_timestamp(
    evidence_inputs,
):
    evidence_inputs["evaluation_time"] = EVALUATION_TIME + timedelta(microseconds=999)

    evidence = collect_reset_evidence(**evidence_inputs)

    assert evidence.evaluation_time == EVALUATION_TIME

    assert evidence.scraped_at == SCRAPED_AT

    assert evidence.target_instance == (TARGET_LABELS["instance"])

    assert evidence.minimum_sample_count == 12

    evidence_inputs["metrics_collector"].collect.assert_called_once_with(
        evaluation_time=EVALUATION_TIME.timestamp(),
    )

    for call in evidence_inputs["prometheus_client"].query_instant.call_args_list:
        assert call.kwargs["evaluation_time"] == (EVALUATION_TIME.timestamp())
