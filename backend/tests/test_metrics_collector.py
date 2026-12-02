import httpx
import pytest

from app.observability.metrics import (
    MetricsCollector,
    OperationalMetricsSnapshot,
)
from app.observability.prometheus import PrometheusClient

TIMESTAMP = 1796190895.0

AVAILABILITY_QUERY = 'up{job="demo-api"}'

REQUEST_RATE_QUERY = 'sum(rate(opspilot_demo_http_requests_total{job="demo-api"}[1m]))'

ERROR_RATE_QUERY = (
    "100 * (sum(rate(opspilot_demo_http_requests_total"
    '{job="demo-api",status=~"5.."}[1m]))'
    f" or 0 * {REQUEST_RATE_QUERY}) / {REQUEST_RATE_QUERY}"
)

LATENCY_QUERY = (
    "histogram_quantile(0.95, sum by (le) ("
    "rate(opspilot_demo_http_request_duration_seconds_bucket"
    '{job="demo-api"}[1m])))'
)


def collect_metrics(overrides=None):
    measurements = {
        AVAILABILITY_QUERY: ["1"],
        REQUEST_RATE_QUERY: ["4.8"],
        ERROR_RATE_QUERY: ["0"],
        LATENCY_QUERY: ["0.0047"],
    }

    measurements.update(overrides or {})

    executed_queries = []

    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/api/v1/query"

        assert float(request.url.params["time"]) == TIMESTAMP

        query = request.url.params["query"]

        assert query in measurements

        executed_queries.append(query)

        values = measurements[query]

        if values is None:
            return httpx.Response(
                503,
                json={"status": "error"},
            )

        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [
                        {
                            "metric": {},
                            "value": [TIMESTAMP, value],
                        }
                        for value in values
                    ],
                },
            },
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        collector = MetricsCollector(PrometheusClient(http_client))

        snapshot = collector.collect(
            evaluation_time=TIMESTAMP,
        )

    assert len(executed_queries) == 4
    assert set(executed_queries) == set(measurements)

    return snapshot


def test_collect_returns_operational_metrics_snapshot():
    snapshot = collect_metrics()

    assert isinstance(
        snapshot,
        OperationalMetricsSnapshot,
    )

    assert snapshot.service_name == "demo-api"
    assert snapshot.evaluation_time == TIMESTAMP
    assert snapshot.availability == 1.0
    assert snapshot.request_rate == 4.8
    assert snapshot.error_rate_percent == 0.0
    assert snapshot.p95_latency_seconds == 0.0047
    assert snapshot.unavailable == {}


def test_dependency_failure_preserves_target_availability():
    snapshot = collect_metrics(
        {
            ERROR_RATE_QUERY: ["100"],
        }
    )

    assert snapshot.availability == 1.0
    assert snapshot.error_rate_percent == 100.0
    assert snapshot.unavailable == {}


def test_high_latency_measurement_is_preserved():
    snapshot = collect_metrics(
        {
            REQUEST_RATE_QUERY: ["0.8"],
            LATENCY_QUERY: ["1.475"],
        }
    )

    assert snapshot.request_rate == 0.8
    assert snapshot.error_rate_percent == 0.0
    assert snapshot.p95_latency_seconds == 1.475
    assert snapshot.unavailable == {}


def test_unavailable_target_preserves_zero():
    snapshot = collect_metrics(
        {
            AVAILABILITY_QUERY: ["0"],
        }
    )

    assert snapshot.availability == 0.0
    assert "availability" not in snapshot.unavailable


def test_no_traffic_does_not_imply_healthy_processing():
    snapshot = collect_metrics(
        {
            REQUEST_RATE_QUERY: ["0"],
            ERROR_RATE_QUERY: ["NaN"],
            LATENCY_QUERY: ["NaN"],
        }
    )

    assert snapshot.availability == 1.0
    assert snapshot.request_rate == 0.0
    assert snapshot.error_rate_percent is None
    assert snapshot.p95_latency_seconds is None

    assert snapshot.unavailable == {
        "error_rate_percent": "non_finite",
        "p95_latency_seconds": "non_finite",
    }


@pytest.mark.parametrize(
    "values, expected_reason",
    [
        ([], "no_data"),
        (["NaN"], "non_finite"),
        (["+Inf"], "non_finite"),
        (["-Inf"], "non_finite"),
        (["10", "20"], "ambiguous"),
        (None, "query_failed"),
        (["-1"], "out_of_range"),
        (["101"], "out_of_range"),
    ],
)
def test_unavailable_error_measurement_preserves_other_metrics(
    values,
    expected_reason,
):
    snapshot = collect_metrics(
        {
            ERROR_RATE_QUERY: values,
        }
    )

    assert snapshot.error_rate_percent is None

    assert snapshot.unavailable == {
        "error_rate_percent": expected_reason,
    }

    assert snapshot.availability == 1.0
    assert snapshot.request_rate == 4.8
    assert snapshot.p95_latency_seconds == 0.0047


@pytest.mark.parametrize(
    "query, field, value",
    [
        (AVAILABILITY_QUERY, "availability", "-1"),
        (AVAILABILITY_QUERY, "availability", "2"),
        (AVAILABILITY_QUERY, "availability", "0.5"),
        (REQUEST_RATE_QUERY, "request_rate", "-0.1"),
        (LATENCY_QUERY, "p95_latency_seconds", "-1"),
    ],
)
def test_invalid_metric_ranges_are_rejected(
    query,
    field,
    value,
):
    snapshot = collect_metrics(
        {
            query: [value],
        }
    )

    assert getattr(snapshot, field) is None

    assert snapshot.unavailable == {
        field: "out_of_range",
    }


def test_all_queries_can_fail_independently():
    snapshot = collect_metrics(
        {
            AVAILABILITY_QUERY: None,
            REQUEST_RATE_QUERY: None,
            ERROR_RATE_QUERY: None,
            LATENCY_QUERY: None,
        }
    )

    assert snapshot.availability is None
    assert snapshot.request_rate is None
    assert snapshot.error_rate_percent is None
    assert snapshot.p95_latency_seconds is None

    assert snapshot.unavailable == {
        "availability": "query_failed",
        "request_rate": "query_failed",
        "error_rate_percent": "query_failed",
        "p95_latency_seconds": "query_failed",
    }
