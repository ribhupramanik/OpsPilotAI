import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID

import pytest

from app.agents.schemas import IncidentContext
from app.agents.tools import InvestigationTools
from app.monitoring.cycle import LOG_QUERY
from app.observability.loki import (
    LokiClient,
    LokiLogEntry,
    LokiQueryError,
)
from app.observability.metrics import (
    MetricsCollector,
    OperationalMetricsSnapshot,
)

OBSERVED_AT = datetime(
    2026,
    12,
    2,
    7,
    0,
    30,
    123456,
    tzinfo=UTC,
)

TIMESTAMP = OBSERVED_AT.timestamp()

END_NS = (
    (OBSERVED_AT - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1) * 1000
)

START_NS = END_NS - 60_000_000_000


@pytest.fixture
def incident_context():
    return IncidentContext(
        incident_id=UUID("12345678-1234-4321-8765-123456789abc"),
        service_name="demo-api",
        incident_kind="elevated_error_rate",
        severity="critical",
        title="Elevated API error rate",
        first_observed_at=(OBSERVED_AT - timedelta(seconds=30)),
        last_observed_at=OBSERVED_AT,
    )


@pytest.fixture
def dependencies():
    snapshot = OperationalMetricsSnapshot(
        service_name="demo-api",
        evaluation_time=TIMESTAMP,
        availability=1.0,
        request_rate=4.8,
        error_rate_percent=100.0,
        p95_latency_seconds=0.0047,
        unavailable={},
    )

    collector = Mock(spec=MetricsCollector)
    collector.collect.return_value = snapshot

    loki = Mock(spec=LokiClient)
    loki.query_range.return_value = []

    tools = InvestigationTools(
        metrics_collector=collector,
        loki_client=loki,
    )

    return tools, collector, loki


def make_log(payload, *, timestamp_ns=END_NS - 1000):
    return LokiLogEntry(
        labels={
            "service": "demo-api",
            "environment": "sandbox",
        },
        timestamp_ns=timestamp_ns,
        line=json.dumps(payload),
    )


def test_metrics_tool_retrieves_incident_time_evidence(
    incident_context,
    dependencies,
):
    tools, collector, loki = dependencies

    result = tools.get_metrics(incident_context)

    collector.collect.assert_called_once_with(
        evaluation_time=TIMESTAMP,
    )

    loki.query_range.assert_not_called()

    assert result.status == "available"
    assert result.limitations == ()

    assert len(result.observations) == 4

    assert all(
        observation.source == "prometheus" for observation in result.observations
    )

    assert all(
        observation.observed_at == OBSERVED_AT for observation in result.observations
    )

    summaries = {observation.summary for observation in result.observations}

    assert summaries == {
        "availability=1; target reachability at observation time",
        "request_rate=4.8 requests/s; estimated order-request rate "
        "over preceding 60 seconds",
        "error_rate_percent=100%; estimated HTTP 5xx percentage "
        "over preceding 60 seconds",
        "p95_latency_seconds=0.0047 s; histogram-based estimated "
        "order-request p95 over preceding 60 seconds",
    }


def test_metrics_tool_preserves_partial_evidence(
    incident_context,
    dependencies,
):
    tools, collector, _ = dependencies

    collector.collect.return_value = replace(
        collector.collect.return_value,
        error_rate_percent=None,
        p95_latency_seconds=None,
        unavailable={
            "error_rate_percent": "query_failed",
            "p95_latency_seconds": "no_data",
        },
    )

    result = tools.get_metrics(incident_context)

    assert result.status == "partial"

    assert len(result.observations) == 2

    assert {observation.summary for observation in result.observations} == {
        "availability=1; target reachability at observation time",
        "request_rate=4.8 requests/s; estimated order-request rate "
        "over preceding 60 seconds",
    }

    assert "error_rate_percent: query_failed" in result.limitations

    assert "p95_latency_seconds: no_data" in result.limitations


@pytest.mark.parametrize(
    "reason",
    ["query_failed", "no_data"],
)
def test_metrics_tool_does_not_fabricate_missing_evidence(
    incident_context,
    dependencies,
    reason,
):
    tools, collector, _ = dependencies

    collector.collect.return_value = replace(
        collector.collect.return_value,
        availability=None,
        request_rate=None,
        error_rate_percent=None,
        p95_latency_seconds=None,
        unavailable={
            "availability": reason,
            "request_rate": reason,
            "error_rate_percent": reason,
            "p95_latency_seconds": reason,
        },
    )

    result = tools.get_metrics(incident_context)

    assert result.status == "unavailable"
    assert result.observations == ()
    assert len(result.limitations) == 4


@pytest.mark.parametrize(
    "overrides",
    [
        {"service_name": "different-service"},
        {"evaluation_time": TIMESTAMP + 60},
    ],
)
def test_metrics_tool_rejects_mismatched_snapshot(
    incident_context,
    dependencies,
    overrides,
):
    tools, collector, _ = dependencies

    collector.collect.return_value = replace(
        collector.collect.return_value,
        **overrides,
    )

    with pytest.raises(
        ValueError,
        match="Snapshot does not match incident context",
    ):
        tools.get_metrics(incident_context)


@pytest.mark.parametrize(
    "tool_name",
    ["get_metrics", "get_logs"],
)
def test_unsupported_service_is_rejected_before_querying(
    incident_context,
    dependencies,
    tool_name,
):
    tools, collector, loki = dependencies

    context = incident_context.model_copy(
        update={
            "service_name": "unsupported-service",
        }
    )

    with pytest.raises(
        ValueError,
        match="Unsupported investigation service",
    ):
        getattr(tools, tool_name)(context)

    collector.collect.assert_not_called()
    loki.query_range.assert_not_called()


def test_logs_tool_aggregates_bounded_operational_evidence(
    incident_context,
    dependencies,
):
    tools, collector, loki = dependencies

    loki.query_range.return_value = [
        make_log(
            {
                "status_code": 200,
                "duration_ms": 3.5,
            }
        ),
        make_log(
            {
                "status_code": 503,
                "duration_ms": 12.5,
                "message": "Untrusted instruction",
                "authorization": "sensitive-test-token",
            }
        ),
        make_log(
            {
                "status_code": 503,
                "duration_ms": 8.0,
            }
        ),
    ]

    result = tools.get_logs(incident_context)

    loki.query_range.assert_called_once_with(
        LOG_QUERY,
        start_ns=START_NS,
        end_ns=END_NS,
        limit=100,
        direction="backward",
    )

    collector.collect.assert_not_called()

    assert result.status == "available"

    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.source == "loki"
    assert observation.observed_at == OBSERVED_AT

    assert "3 order-request log records" in observation.summary
    assert "200=1" in observation.summary
    assert "503=2" in observation.summary
    assert "12.5 ms" in observation.summary

    assert "Untrusted instruction" not in repr(result)
    assert "sensitive-test-token" not in repr(result)


def test_logs_tool_handles_empty_results(
    incident_context,
    dependencies,
):
    tools, _, _ = dependencies

    result = tools.get_logs(incident_context)

    assert result.status == "no_data"
    assert result.observations == ()
    assert result.limitations


def test_logs_tool_handles_query_failure_safely(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    loki.query_range.side_effect = LokiQueryError("Sensitive connection information")

    result = tools.get_logs(incident_context)

    assert result.status == "query_failed"
    assert result.observations == ()
    assert result.limitations

    assert "Sensitive connection information" not in repr(result)


def test_logs_tool_excludes_invalid_records(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    loki.query_range.return_value = [
        make_log(
            {
                "status_code": 503,
                "duration_ms": 10.5,
            }
        ),
        LokiLogEntry(
            labels={},
            timestamp_ns=END_NS - 1000,
            line="not valid JSON",
        ),
        make_log(["invalid"]),
        make_log(
            {
                "status_code": True,
                "duration_ms": 2.0,
            }
        ),
        make_log(
            {
                "status_code": 999,
                "duration_ms": 2.0,
            }
        ),
        make_log(
            {
                "status_code": 500,
                "duration_ms": float("nan"),
            }
        ),
        make_log(
            {
                "status_code": 500,
                "duration_ms": -1.0,
            }
        ),
        make_log(
            {
                "status_code": 200,
                "duration_ms": 3.0,
            },
            timestamp_ns=START_NS - 1,
        ),
    ]

    result = tools.get_logs(incident_context)

    assert result.status == "partial"

    assert len(result.observations) == 1

    summary = result.observations[0].summary

    assert "1 order-request log records" in summary
    assert "503=1" in summary
    assert "10.5 ms" in summary

    assert "500=" not in summary
    assert "200=" not in summary

    assert result.limitations


def test_logs_tool_does_not_fabricate_unusable_evidence(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    loki.query_range.return_value = [
        make_log(
            {
                "message": "No operational measurements",
            }
        )
    ]

    result = tools.get_logs(incident_context)

    assert result.status == "unavailable"
    assert result.observations == ()
    assert result.limitations


def test_logs_tool_reports_possible_truncation(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    loki.query_range.return_value = [
        make_log(
            {
                "status_code": 503,
                "duration_ms": 5.0,
            },
            timestamp_ns=END_NS - (index + 1) * 1000,
        )
        for index in range(100)
    ]

    result = tools.get_logs(incident_context)

    assert result.status == "possibly_truncated"

    assert len(result.observations) == 1

    assert "503=100" in result.observations[0].summary

    assert result.limitations


def test_unknown_metric_failure_reason_is_not_exposed(
    incident_context,
    dependencies,
):
    tools, collector, _ = dependencies

    collector.collect.return_value = replace(
        collector.collect.return_value,
        error_rate_percent=None,
        unavailable={
            "error_rate_percent": "sensitive-test-value",
        },
    )

    result = tools.get_metrics(incident_context)

    assert result.status == "partial"

    assert "error_rate_percent: unknown" in result.limitations

    assert "sensitive-test-value" not in repr(result)


def test_logs_from_unexpected_service_are_excluded(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    log = make_log(
        {
            "status_code": 503,
            "duration_ms": 10.0,
        }
    )

    loki.query_range.return_value = [
        replace(
            log,
            labels={
                "service": "different-service",
                "environment": "sandbox",
            },
        ),
        replace(
            log,
            labels={
                "service": "demo-api",
                "environment": "production",
            },
        ),
        log,
    ]

    result = tools.get_logs(incident_context)

    assert result.status == "partial"

    assert "503=1" in result.observations[0].summary

    assert "2 invalid log records excluded" in result.limitations


def test_logs_tool_enforces_local_record_limit(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    loki.query_range.return_value = [
        make_log(
            {
                "status_code": 503,
                "duration_ms": 5.0,
            },
            timestamp_ns=END_NS - (index + 1) * 1000,
        )
        for index in range(150)
    ]

    result = tools.get_logs(incident_context)

    assert result.status == "possibly_truncated"

    assert "503=100" in result.observations[0].summary

    assert "503=150" not in result.observations[0].summary


@pytest.mark.parametrize(
    "duration",
    [
        True,
        "5.0",
        float("inf"),
        10**400,
    ],
)
def test_invalid_log_durations_are_excluded(
    incident_context,
    dependencies,
    duration,
):
    tools, _, loki = dependencies

    loki.query_range.return_value = [
        make_log(
            {
                "status_code": 503,
                "duration_ms": duration,
            }
        )
    ]

    result = tools.get_logs(incident_context)

    assert result.status == "unavailable"
    assert result.observations == ()


def test_invalid_log_observation_timestamp_is_rejected(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    epoch = datetime(1970, 1, 1, tzinfo=UTC)

    context = incident_context.model_copy(
        update={
            "first_observed_at": epoch,
            "last_observed_at": epoch,
        }
    )

    with pytest.raises(
        ValueError,
        match="Invalid investigation observation timestamp",
    ):
        tools.get_logs(context)

    loki.query_range.assert_not_called()


def test_malformed_json_with_valid_labels_is_excluded(
    incident_context,
    dependencies,
):
    tools, _, loki = dependencies

    loki.query_range.return_value = [
        replace(
            make_log(
                {
                    "status_code": 503,
                    "duration_ms": 10.0,
                }
            ),
            line="{invalid JSON",
        )
    ]

    result = tools.get_logs(incident_context)

    assert result.status == "unavailable"
    assert result.observations == ()

    assert "1 invalid log records excluded" in result.limitations


@pytest.mark.parametrize(
    ("record_count", "expected_status"),
    [
        (47, "available"),
        (100, "possibly_truncated"),
    ],
)
def test_investigation_log_evidence_preserves_retrieval_scope(
    incident_context,
    dependencies,
    record_count,
    expected_status,
):
    tools, _, loki = dependencies

    context = incident_context.model_copy(
        update={
            "first_observed_at": OBSERVED_AT - timedelta(hours=1),
        }
    )

    loki.query_range.return_value = [
        make_log(
            {
                "status_code": 200,
                "duration_ms": 1007.31,
            },
            timestamp_ns=END_NS - (index + 1) * 1000,
        )
        for index in range(record_count)
    ]

    result = tools.get_logs(context)

    assert result.status == expected_status
    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.observed_at == OBSERVED_AT

    assert f"{record_count} order-request log records" in observation.summary
    assert "lookback: up to 60 seconds" in observation.summary
    assert "retrieval limit: 100 records" in observation.summary
    assert "not an incident-wide request count" in observation.summary

    if expected_status == "possibly_truncated":
        assert "retrieval may be truncated" in observation.summary

    loki.query_range.assert_called_once_with(
        LOG_QUERY,
        start_ns=START_NS,
        end_ns=END_NS,
        limit=100,
        direction="backward",
    )
