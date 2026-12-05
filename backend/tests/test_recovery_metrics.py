from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from app.observability.prometheus import (
    PrometheusClient,
    PrometheusQueryError,
    PrometheusSample,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.recovery_metrics import (
    RecoveryMetricsEvidence,
    collect_recovery_metrics,
)

RECOVERY_STARTED_AT = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)

NOW = RECOVERY_STARTED_AT + timedelta(seconds=75)

SCRAPED_AT = NOW - timedelta(seconds=5)

TARGET_INSTANCE = "demo-api:8000"

TARGET_LABELS = {
    "job": "demo-api",
    "instance": TARGET_INSTANCE,
}

TARGET_SELECTOR = '{job="demo-api",instance="demo-api:8000"}'

UP = f"up{TARGET_SELECTOR}"

REQUESTS = f"opspilot_demo_http_requests_total{TARGET_SELECTOR}"

ERROR_REQUESTS = (
    "opspilot_demo_http_requests_total"
    '{job="demo-api",instance="demo-api:8000",status=~"5.."}'
)

LATENCY = f"opspilot_demo_http_request_duration_seconds_bucket{TARGET_SELECTOR}"

UP_TIMESTAMP_QUERY = 'timestamp(up{job="demo-api"})'

REQUEST_TIMESTAMP_QUERY = f"timestamp({REQUESTS})"

LATENCY_TIMESTAMP_QUERY = f"timestamp({LATENCY})"

UP_COUNT_QUERY = f"count_over_time({UP}[1m])"

REQUEST_COUNT_QUERY = f"count_over_time({REQUESTS}[1m])"

LATENCY_COUNT_QUERY = f"count_over_time({LATENCY}[1m])"

AVAILABILITY_QUERY = f"min_over_time({UP}[1m])"

REQUEST_RATE_QUERY = f"sum(rate({REQUESTS}[1m]))"

ERROR_RATE_QUERY = (
    f"100 * (sum(rate({ERROR_REQUESTS}[1m]))"
    f" or 0 * {REQUEST_RATE_QUERY})"
    f" / {REQUEST_RATE_QUERY}"
)

LATENCY_QUERY = f"histogram_quantile(0.95, sum by (le) (rate({LATENCY}[1m])))"


def make_sample(labels, value):
    return PrometheusSample(
        labels=dict(labels),
        timestamp=NOW.timestamp(),
        value=value,
    )


@pytest.fixture
def query_results():
    request_labels = [
        {
            **TARGET_LABELS,
            "method": "GET",
            "route": "/orders/{order_id}",
            "status": status,
        }
        for status in ("200", "503")
    ]

    latency_labels = [
        {
            **TARGET_LABELS,
            "method": "GET",
            "route": "/orders/{order_id}",
            "le": boundary,
        }
        for boundary in ("0.25", "0.5", "+Inf")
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
        UP_COUNT_QUERY: [make_sample(TARGET_LABELS, 12.0)],
        REQUEST_COUNT_QUERY: [make_sample(labels, 11.0) for labels in request_labels],
        LATENCY_COUNT_QUERY: [make_sample(labels, 10.0) for labels in latency_labels],
        AVAILABILITY_QUERY: [make_sample(TARGET_LABELS, 1.0)],
        REQUEST_RATE_QUERY: [make_sample({}, 5.0)],
        ERROR_RATE_QUERY: [make_sample({}, 0.0)],
        LATENCY_QUERY: [make_sample({}, 0.12)],
    }


@pytest.fixture
def recovery_metrics_inputs(query_results):
    client = Mock(spec=PrometheusClient)

    def query_instant(query, *, evaluation_time):
        assert evaluation_time == NOW.timestamp()

        return query_results[query]

    client.query_instant.side_effect = query_instant

    return {
        "target_instance": TARGET_INSTANCE,
        "recovery_started_at": RECOVERY_STARTED_AT,
        "evaluation_time": NOW,
        "prometheus_client": client,
    }


def test_collect_recovery_metrics(
    recovery_metrics_inputs,
    query_results,
):
    evidence = collect_recovery_metrics(
        **recovery_metrics_inputs,
    )

    assert isinstance(evidence, RecoveryMetricsEvidence)

    assert evidence.evaluation_time == NOW
    assert evidence.scraped_at == SCRAPED_AT
    assert evidence.target_instance == TARGET_INSTANCE
    assert evidence.minimum_sample_count == 10
    assert evidence.availability == 1.0
    assert evidence.request_rate == 5.0
    assert evidence.error_rate_percent == 0.0
    assert evidence.p95_latency_seconds == 0.12

    client = recovery_metrics_inputs["prometheus_client"]

    calls = client.query_instant.call_args_list

    assert len(calls) == len(query_results)

    assert {invocation.args[0] for invocation in calls} == set(query_results)


def test_collect_recovery_metrics_normalizes_timestamp(
    recovery_metrics_inputs,
):
    recovery_metrics_inputs["evaluation_time"] = NOW + timedelta(microseconds=999)

    evidence = collect_recovery_metrics(
        **recovery_metrics_inputs,
    )

    assert evidence.evaluation_time == NOW
    assert evidence.scraped_at == SCRAPED_AT


def test_collect_recovery_metrics_preserves_unhealthy_measurements(
    recovery_metrics_inputs,
    query_results,
):
    query_results[AVAILABILITY_QUERY] = [make_sample(TARGET_LABELS, 0.0)]

    query_results[REQUEST_RATE_QUERY] = [make_sample({}, 0.1)]

    query_results[ERROR_RATE_QUERY] = [make_sample({}, 25.0)]

    query_results[LATENCY_QUERY] = [make_sample({}, 0.9)]

    evidence = collect_recovery_metrics(
        **recovery_metrics_inputs,
    )

    assert evidence.availability == 0.0
    assert evidence.request_rate == 0.1
    assert evidence.error_rate_percent == 25.0
    assert evidence.p95_latency_seconds == 0.9


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        (
            {
                "evaluation_time": (NOW - timedelta(seconds=1)),
            },
            "recovery_window_incomplete",
        ),
        (
            {
                "evaluation_time": (NOW.replace(tzinfo=None)),
            },
            "invalid_recovery_timestamp",
        ),
        (
            {
                "recovery_started_at": (RECOVERY_STARTED_AT.replace(tzinfo=None)),
            },
            "invalid_recovery_timestamp",
        ),
        (
            {
                "recovery_started_at": (NOW + timedelta(seconds=1)),
            },
            "invalid_recovery_timestamp",
        ),
        (
            {"target_instance": ""},
            "recovery_target_mismatch",
        ),
        (
            {"target_instance": None},
            "recovery_target_mismatch",
        ),
    ],
)
def test_collect_recovery_metrics_rejects_invalid_window(
    recovery_metrics_inputs,
    overrides,
    expected_error,
):
    recovery_metrics_inputs.update(overrides)

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == expected_error

    client = recovery_metrics_inputs["prometheus_client"]

    client.query_instant.assert_not_called()


def test_collect_recovery_metrics_handles_query_failure(
    recovery_metrics_inputs,
):
    client = recovery_metrics_inputs["prometheus_client"]

    client.query_instant.side_effect = PrometheusQueryError(
        "Sensitive Prometheus connection details",
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "scrape_query_failed"
    assert "Sensitive" not in str(captured.value)


@pytest.mark.parametrize(
    "query",
    [
        UP_TIMESTAMP_QUERY,
        REQUEST_TIMESTAMP_QUERY,
        LATENCY_TIMESTAMP_QUERY,
        UP_COUNT_QUERY,
        REQUEST_COUNT_QUERY,
        LATENCY_COUNT_QUERY,
        AVAILABILITY_QUERY,
        REQUEST_RATE_QUERY,
        ERROR_RATE_QUERY,
        LATENCY_QUERY,
    ],
)
def test_collect_recovery_metrics_rejects_missing_series(
    recovery_metrics_inputs,
    query_results,
    query,
):
    query_results[query] = []

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "scrape_evidence_missing"


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("different_target", "scrape_target_mismatch"),
        ("multiple_targets", "scrape_target_mismatch"),
        ("wrong_job", "scrape_target_mismatch"),
        ("different_scrape", "scrape_timestamp_mismatch"),
        ("stale_scrape", "scrape_not_fresh"),
        ("future_scrape", "scrape_not_fresh"),
        ("invalid_scrape", "invalid_scrape_evidence"),
        ("wrong_query_time", "invalid_scrape_evidence"),
        ("duplicate_series", "invalid_scrape_evidence"),
    ],
)
def test_collect_recovery_metrics_rejects_invalid_scrapes(
    recovery_metrics_inputs,
    query_results,
    scenario,
    expected_error,
):
    up_samples = query_results[UP_TIMESTAMP_QUERY]

    if scenario == "different_target":
        up_samples[0] = replace(
            up_samples[0],
            labels={
                **TARGET_LABELS,
                "instance": "replacement:8000",
            },
        )

    elif scenario == "multiple_targets":
        up_samples.append(
            replace(
                up_samples[0],
                labels={
                    **TARGET_LABELS,
                    "instance": "replacement:8000",
                },
            ),
        )

    elif scenario == "wrong_job":
        up_samples[0] = replace(
            up_samples[0],
            labels={
                **TARGET_LABELS,
                "job": "another-api",
            },
        )

    elif scenario == "different_scrape":
        samples = query_results[REQUEST_TIMESTAMP_QUERY]

        samples[0] = replace(
            samples[0],
            value=SCRAPED_AT.timestamp() - 5,
        )

    elif scenario == "stale_scrape":
        up_samples[0] = replace(
            up_samples[0],
            value=NOW.timestamp() - 16,
        )

    elif scenario == "future_scrape":
        up_samples[0] = replace(
            up_samples[0],
            value=NOW.timestamp() + 1,
        )

    elif scenario == "invalid_scrape":
        up_samples[0] = replace(
            up_samples[0],
            value=None,
        )

    elif scenario == "wrong_query_time":
        up_samples[0] = replace(
            up_samples[0],
            timestamp=NOW.timestamp() - 1,
        )

    elif scenario == "duplicate_series":
        samples = query_results[LATENCY_TIMESTAMP_QUERY]

        samples.append(samples[0])

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == expected_error


@pytest.mark.parametrize(
    "query",
    [
        UP_COUNT_QUERY,
        REQUEST_COUNT_QUERY,
        LATENCY_COUNT_QUERY,
    ],
)
@pytest.mark.parametrize(
    "value",
    [7.0, 8.5, True, None, float("inf")],
)
def test_collect_recovery_metrics_rejects_invalid_sample_counts(
    recovery_metrics_inputs,
    query_results,
    query,
    value,
):
    samples = query_results[query]

    samples[0] = replace(
        samples[0],
        value=value,
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "metric_window_incomplete"


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_series",
        "unexpected_series",
        "duplicate_series",
    ],
)
def test_collect_recovery_metrics_rejects_count_series_mismatch(
    recovery_metrics_inputs,
    query_results,
    scenario,
):
    samples = query_results[REQUEST_COUNT_QUERY]

    if scenario == "missing_series":
        samples.pop()

    elif scenario == "unexpected_series":
        samples.append(
            make_sample(
                {
                    **samples[0].labels,
                    "status": "404",
                },
                12.0,
            ),
        )

    elif scenario == "duplicate_series":
        samples.append(samples[0])

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "metric_window_incomplete"


@pytest.mark.parametrize(
    ("query", "value"),
    [
        (AVAILABILITY_QUERY, 2.0),
        (AVAILABILITY_QUERY, True),
        (REQUEST_RATE_QUERY, -1.0),
        (REQUEST_RATE_QUERY, None),
        (ERROR_RATE_QUERY, -1.0),
        (ERROR_RATE_QUERY, 101.0),
        (ERROR_RATE_QUERY, float("nan")),
        (LATENCY_QUERY, -0.1),
        (LATENCY_QUERY, float("inf")),
    ],
)
def test_collect_recovery_metrics_rejects_invalid_measurements(
    recovery_metrics_inputs,
    query_results,
    query,
    value,
):
    query_results[query][0] = replace(
        query_results[query][0],
        value=value,
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "invalid_recovery_metrics"


@pytest.mark.parametrize(
    "query",
    [
        AVAILABILITY_QUERY,
        REQUEST_RATE_QUERY,
        ERROR_RATE_QUERY,
        LATENCY_QUERY,
    ],
)
def test_collect_recovery_metrics_rejects_ambiguous_measurements(
    recovery_metrics_inputs,
    query_results,
    query,
):
    samples = query_results[query]

    samples.append(samples[0])

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "invalid_recovery_metrics"


def test_collect_recovery_metrics_rejects_wrong_availability_target(
    recovery_metrics_inputs,
    query_results,
):
    query_results[AVAILABILITY_QUERY] = [
        make_sample(
            {
                **TARGET_LABELS,
                "instance": "replacement:8000",
            },
            1.0,
        )
    ]

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "scrape_target_mismatch"


def test_collect_recovery_metrics_rejects_unaggregated_measurements(
    recovery_metrics_inputs,
    query_results,
):
    query_results[REQUEST_RATE_QUERY] = [make_sample(TARGET_LABELS, 5.0)]

    with pytest.raises(ExecutionSafetyError) as captured:
        collect_recovery_metrics(
            **recovery_metrics_inputs,
        )

    assert captured.value.code == "invalid_recovery_metrics"
