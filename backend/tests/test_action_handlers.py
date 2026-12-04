from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app.agents.tools import InvestigationTools
from app.monitoring.cycle import (
    LOG_LIMIT,
    LOG_QUERY,
    LOG_WINDOW_SECONDS,
    NANOSECONDS_PER_SECOND,
)
from app.observability.loki import LokiClient, LokiQueryError
from app.observability.metrics import (
    MetricsCollector,
    OperationalMetricsSnapshot,
)
from app.remediation.action_handlers import (
    check_service_health,
    inspect_service_logs,
    inspect_service_metrics,
)

BASE_URL = "http://127.0.0.1:8002"


def test_check_service_health_returns_structured_result():
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            200,
            json={
                "service": "demo-api",
                "status": "healthy",
            },
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "succeeded",
        "details": {
            "service_name": "demo-api",
            "http_status": 200,
            "health_endpoint_ok": True,
        },
    }

    assert len(requests) == 1

    request = requests[0]

    assert request.method == "GET"
    assert str(request.url) == f"{BASE_URL}/health"
    assert request.content == b""

    assert "x-demo-fault-token" not in request.headers


@pytest.mark.parametrize(
    "status_code",
    [204, 302, 404, 500, 503],
)
def test_check_service_health_handles_unexpected_http_status(
    status_code,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            status_code,
            headers={
                "Location": "https://example.com/redirect",
            },
            text="Sensitive internal service information",
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "failed",
        "error_code": "health_http_error",
        "details": {
            "service_name": "demo-api",
            "http_status": status_code,
            "health_endpoint_ok": False,
        },
    }

    assert len(requests) == 1

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "response_body",
    [
        b'{"service":"another-api","status":"healthy"}',
        b'{"service":"demo-api","status":"unhealthy"}',
        b'["demo-api","healthy"]',
        b"invalid-json",
        (
            b'{"service":"demo-api","status":"healthy",'
            b'"secret":"Sensitive internal information"}'
        ),
    ],
)
def test_check_service_health_rejects_invalid_response(
    response_body,
):
    def handler(request):
        return httpx.Response(
            200,
            content=response_body,
            headers={
                "Content-Type": "application/json",
            },
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "failed",
        "error_code": "invalid_health_response",
        "details": {
            "service_name": "demo-api",
            "http_status": 200,
            "health_endpoint_ok": False,
        },
    }

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "error_type",
    [
        httpx.ConnectError,
        httpx.ReadTimeout,
        httpx.RemoteProtocolError,
    ],
)
def test_check_service_health_handles_transport_errors(
    error_type,
):
    requests = []

    def handler(request):
        requests.append(request)

        raise error_type(
            "Sensitive internal connection information",
            request=request,
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "failed",
        "error_code": "health_request_failed",
        "details": {
            "service_name": "demo-api",
            "health_endpoint_ok": False,
        },
    }

    assert len(requests) == 1

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "target_service",
    [
        "production-api",
        "unknown-service",
        "http://example.com",
        "../internal/faults",
    ],
)
def test_check_service_health_rejects_unsupported_target(
    target_service,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(200)

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        with pytest.raises(
            ValueError,
            match="Unsupported remediation target",
        ):
            check_service_health(
                demo_http=client,
                target_service=target_service,
            )

    assert requests == []


EVALUATION_TIME = datetime(2026, 12, 4, 5, 45, tzinfo=UTC)

METRIC_FIELDS = (
    "availability",
    "request_rate",
    "error_rate_percent",
    "p95_latency_seconds",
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


@pytest.fixture
def loki_client():
    return Mock(spec=LokiClient)


@pytest.fixture
def investigation_tools(
    metrics_collector,
    loki_client,
):
    return InvestigationTools(
        metrics_collector=metrics_collector,
        loki_client=loki_client,
    )


def test_inspect_service_metrics_returns_numeric_measurements(
    metrics_collector,
):
    result = inspect_service_metrics(
        metrics_collector=metrics_collector,
        target_service="demo-api",
        evaluation_time=EVALUATION_TIME,
    )

    assert result == {
        "action": "inspect_service_metrics",
        "status": "succeeded",
        "details": {
            "service_name": "demo-api",
            "evaluation_time": EVALUATION_TIME.isoformat(),
            "collection_status": "available",
            "availability": 1.0,
            "request_rate": 5.0,
            "error_rate_percent": 100.0,
            "p95_latency_seconds": 0.25,
            "unavailable": {},
        },
    }

    metrics_collector.collect.assert_called_once_with(
        evaluation_time=EVALUATION_TIME.timestamp(),
    )


@pytest.mark.parametrize(
    ("missing_fields", "collection_status"),
    [
        (
            ("error_rate_percent",),
            "partial",
        ),
        (
            METRIC_FIELDS,
            "unavailable",
        ),
    ],
)
def test_inspect_service_metrics_handles_missing_measurements(
    metrics_collector,
    metric_snapshot,
    missing_fields,
    collection_status,
):
    unavailable = {field: "query_failed" for field in missing_fields}

    unavailable[missing_fields[0]] = "Sensitive internal information"

    metrics_collector.collect.return_value = replace(
        metric_snapshot,
        **{field: None for field in missing_fields},
        unavailable=unavailable,
    )

    result = inspect_service_metrics(
        metrics_collector=metrics_collector,
        target_service="demo-api",
        evaluation_time=EVALUATION_TIME,
    )

    assert result["action"] == "inspect_service_metrics"
    assert result["status"] == "failed"

    assert result["error_code"] == ("metrics_incomplete")

    details = result["details"]

    assert details["collection_status"] == collection_status

    for field in missing_fields:
        assert details[field] is None

    for field in set(METRIC_FIELDS) - set(missing_fields):
        assert details[field] == getattr(
            metric_snapshot,
            field,
        )

    assert details["unavailable"] == {
        **unavailable,
        missing_fields[0]: "unknown",
    }

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "overrides",
    [
        {"service_name": "another-api"},
        {"evaluation_time": 1.0},
    ],
)
def test_inspect_service_metrics_rejects_mismatched_snapshot(
    metrics_collector,
    metric_snapshot,
    overrides,
):
    metrics_collector.collect.return_value = replace(
        metric_snapshot,
        **overrides,
    )

    result = inspect_service_metrics(
        metrics_collector=metrics_collector,
        target_service="demo-api",
        evaluation_time=EVALUATION_TIME,
    )

    assert result["status"] == "failed"

    assert result["error_code"] == ("invalid_metrics_snapshot")

    assert result["details"]["collection_status"] == "invalid"

    assert "another-api" not in str(result)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("availability", 2.0),
        ("request_rate", -1.0),
        ("error_rate_percent", 101.0),
        ("p95_latency_seconds", float("nan")),
        ("p95_latency_seconds", float("inf")),
        ("request_rate", True),
    ],
)
def test_inspect_service_metrics_rejects_invalid_measurements(
    metrics_collector,
    metric_snapshot,
    field,
    value,
):
    metrics_collector.collect.return_value = replace(
        metric_snapshot,
        **{field: value},
    )

    result = inspect_service_metrics(
        metrics_collector=metrics_collector,
        target_service="demo-api",
        evaluation_time=EVALUATION_TIME,
    )

    assert result["status"] == "failed"

    assert result["error_code"] == ("invalid_metrics_snapshot")

    assert result["details"]["collection_status"] == "invalid"

    assert field not in result["details"]


END_NS = int(EVALUATION_TIME.timestamp()) * NANOSECONDS_PER_SECOND

START_NS = END_NS - LOG_WINDOW_SECONDS * NANOSECONDS_PER_SECOND


def make_log(
    *,
    line,
    timestamp_ns=None,
    labels=None,
):
    return SimpleNamespace(
        timestamp_ns=(END_NS - 1000 if timestamp_ns is None else timestamp_ns),
        labels=(
            {
                "service": "demo-api",
                "environment": "sandbox",
            }
            if labels is None
            else labels
        ),
        line=line,
    )


@pytest.mark.parametrize(
    "collection_status",
    [
        "available",
        "partial",
        "possibly_truncated",
    ],
)
def test_inspect_service_logs_returns_sanitized_summary(
    investigation_tools,
    loki_client,
    metrics_collector,
    collection_status,
):
    logs = [
        make_log(
            line=(
                '{"status_code":200,'
                '"duration_ms":1.25,'
                '"message":"Sensitive internal information"}'
            ),
        ),
        make_log(
            line=('{"status_code":503,"duration_ms":2.5}'),
        ),
    ]

    expected_summary = (
        "2 order-request log records; "
        "HTTP status counts: 200=1, 503=1; "
        "maximum duration: 2.5 ms"
    )

    expected_limitations = []

    if collection_status == "partial":
        logs.append(
            make_log(
                line="Sensitive invalid log entry",
            )
        )

        expected_limitations = [
            "1 invalid log records excluded",
        ]

    elif collection_status == "possibly_truncated":
        logs = [
            make_log(
                line=('{"status_code":503,"duration_ms":2.5}'),
            )
            for _ in range(LOG_LIMIT)
        ]

        expected_summary = (
            f"{LOG_LIMIT} order-request log records; "
            f"HTTP status counts: 503={LOG_LIMIT}; "
            "maximum duration: 2.5 ms"
        )

        expected_limitations = [
            "Log retrieval limit reached; additional records may exist",
        ]

    loki_client.query_range.return_value = logs

    result = inspect_service_logs(
        investigation_tools=investigation_tools,
        target_service="demo-api",
        evaluation_time=EVALUATION_TIME,
    )

    assert result == {
        "action": "inspect_service_logs",
        "status": "succeeded",
        "details": {
            "service_name": "demo-api",
            "evaluation_time": EVALUATION_TIME.isoformat(),
            "collection_status": collection_status,
            "observations": [
                expected_summary,
            ],
            "limitations": expected_limitations,
        },
    }

    loki_client.query_range.assert_called_once_with(
        LOG_QUERY,
        start_ns=START_NS,
        end_ns=END_NS,
        limit=LOG_LIMIT,
        direction="backward",
    )

    metrics_collector.collect.assert_not_called()

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "collection_status",
    [
        "no_data",
        "unavailable",
    ],
)
def test_inspect_service_logs_handles_missing_evidence(
    investigation_tools,
    loki_client,
    collection_status,
):
    if collection_status == "no_data":
        logs = []

        expected_limitations = [
            "No matching order-request logs were found",
        ]

    else:
        logs = [
            make_log(
                line="Sensitive invalid log record",
            ),
            make_log(
                line='{"status_code":503,"duration_ms":2.5}',
                timestamp_ns=START_NS - 1000,
            ),
            make_log(
                line='{"status_code":503,"duration_ms":2.5}',
                labels={
                    "service": "another-api",
                    "environment": "production",
                },
            ),
        ]

        expected_limitations = [
            "3 invalid log records excluded",
        ]

    loki_client.query_range.return_value = logs

    result = inspect_service_logs(
        investigation_tools=investigation_tools,
        target_service="demo-api",
        evaluation_time=EVALUATION_TIME,
    )

    assert result == {
        "action": "inspect_service_logs",
        "status": "failed",
        "error_code": "logs_unavailable",
        "details": {
            "service_name": "demo-api",
            "evaluation_time": EVALUATION_TIME.isoformat(),
            "collection_status": collection_status,
            "observations": [],
            "limitations": expected_limitations,
        },
    }

    assert "Sensitive" not in str(result)
    assert "another-api" not in str(result)


def test_inspect_service_logs_handles_query_failure(
    investigation_tools,
    loki_client,
):
    loki_client.query_range.side_effect = LokiQueryError(
        "Sensitive Loki connection information"
    )

    result = inspect_service_logs(
        investigation_tools=investigation_tools,
        target_service="demo-api",
        evaluation_time=EVALUATION_TIME,
    )

    assert result == {
        "action": "inspect_service_logs",
        "status": "failed",
        "error_code": "logs_query_failed",
        "details": {
            "service_name": "demo-api",
            "evaluation_time": EVALUATION_TIME.isoformat(),
            "collection_status": "query_failed",
            "observations": [],
            "limitations": [
                "Loki evidence retrieval failed",
            ],
        },
    }

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "action",
    [
        "metrics",
        "logs",
    ],
)
def test_diagnostic_handlers_reject_unsupported_target(
    metrics_collector,
    investigation_tools,
    loki_client,
    action,
):
    with pytest.raises(
        ValueError,
        match="Unsupported remediation target",
    ):
        if action == "metrics":
            inspect_service_metrics(
                metrics_collector=metrics_collector,
                target_service="production-api",
                evaluation_time=EVALUATION_TIME,
            )

        else:
            inspect_service_logs(
                investigation_tools=investigation_tools,
                target_service="production-api",
                evaluation_time=EVALUATION_TIME,
            )

    metrics_collector.collect.assert_not_called()
    loki_client.query_range.assert_not_called()


@pytest.mark.parametrize(
    "action",
    [
        "metrics",
        "logs",
    ],
)
@pytest.mark.parametrize(
    "evaluation_time",
    [
        datetime(2026, 12, 4),
        datetime(1970, 1, 1, tzinfo=UTC),
    ],
)
def test_diagnostic_handlers_reject_invalid_evaluation_time(
    metrics_collector,
    investigation_tools,
    loki_client,
    action,
    evaluation_time,
):
    with pytest.raises(
        ValueError,
        match="Invalid diagnostic evaluation timestamp",
    ):
        if action == "metrics":
            inspect_service_metrics(
                metrics_collector=metrics_collector,
                target_service="demo-api",
                evaluation_time=evaluation_time,
            )

        else:
            inspect_service_logs(
                investigation_tools=investigation_tools,
                target_service="demo-api",
                evaluation_time=evaluation_time,
            )

    metrics_collector.collect.assert_not_called()
    loki_client.query_range.assert_not_called()


@pytest.mark.parametrize(
    ("target_service", "evaluation_time", "message"),
    [
        (
            "production-api",
            EVALUATION_TIME,
            "Unsupported investigation service",
        ),
        (
            "demo-api",
            datetime(2026, 12, 4),
            "Invalid investigation observation timestamp",
        ),
        (
            "demo-api",
            datetime(1970, 1, 1, tzinfo=UTC),
            "Invalid investigation observation timestamp",
        ),
    ],
)
def test_get_logs_at_rejects_invalid_inputs(
    investigation_tools,
    loki_client,
    target_service,
    evaluation_time,
    message,
):
    with pytest.raises(
        ValueError,
        match=message,
    ):
        investigation_tools.get_logs_at(
            target_service=target_service,
            evaluation_time=evaluation_time,
        )

    loki_client.query_range.assert_not_called()
