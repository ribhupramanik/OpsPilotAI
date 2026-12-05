import json
from dataclasses import dataclass
from datetime import UTC, datetime

from app.observability.prometheus import PrometheusClient
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.recovery_evidence import MIN_RECOVERY_AGE
from app.remediation.reset_evidence import (
    _is_aware_datetime,
    _is_finite_number,
    _query_samples,
    _validate_sample_counts,
    _validate_scrape_samples,
)


@dataclass(frozen=True, slots=True)
class RecoveryMetricsEvidence:
    evaluation_time: datetime
    scraped_at: datetime
    target_instance: str
    minimum_sample_count: int
    availability: float
    request_rate: float
    error_rate_percent: float
    p95_latency_seconds: float


def _collect_measurement(
    *,
    prometheus_client: PrometheusClient,
    query: str,
    evaluation_time: float,
    expected_labels: dict[str, str],
    label_error: str,
) -> float:
    samples = _query_samples(
        prometheus_client=prometheus_client,
        query=query,
        evaluation_time=evaluation_time,
    )

    if len(samples) != 1:
        raise ExecutionSafetyError("invalid_recovery_metrics")

    sample = samples[0]

    if sample.labels != expected_labels:
        raise ExecutionSafetyError(label_error)

    value = sample.value

    if not _is_finite_number(value) or value < 0:
        raise ExecutionSafetyError("invalid_recovery_metrics")

    return value


def collect_recovery_metrics(
    *,
    target_instance: str,
    recovery_started_at: datetime,
    evaluation_time: datetime,
    prometheus_client: PrometheusClient,
) -> RecoveryMetricsEvidence:
    if (
        not _is_aware_datetime(recovery_started_at)
        or not _is_aware_datetime(evaluation_time)
        or evaluation_time < recovery_started_at
    ):
        raise ExecutionSafetyError("invalid_recovery_timestamp")

    if not isinstance(target_instance, str) or not target_instance.strip():
        raise ExecutionSafetyError("recovery_target_mismatch")

    evaluation_time = evaluation_time.astimezone(UTC)

    evaluation_time = evaluation_time.replace(
        microsecond=(evaluation_time.microsecond // 1000 * 1000),
    )

    if evaluation_time - recovery_started_at < MIN_RECOVERY_AGE:
        raise ExecutionSafetyError("recovery_window_incomplete")

    timestamp = evaluation_time.timestamp()

    encoded_instance = json.dumps(
        target_instance,
        ensure_ascii=False,
    )

    target_selector = f'{{job="demo-api",instance={encoded_instance}}}'

    error_selector = f'{{job="demo-api",instance={encoded_instance},status=~"5.."}}'

    up = f"up{target_selector}"

    requests = f"opspilot_demo_http_requests_total{target_selector}"

    error_requests = f"opspilot_demo_http_requests_total{error_selector}"

    latency = f"opspilot_demo_http_request_duration_seconds_bucket{target_selector}"

    up_samples = _query_samples(
        prometheus_client=prometheus_client,
        query='timestamp(up{job="demo-api"})',
        evaluation_time=timestamp,
    )

    if len(up_samples) != 1:
        raise ExecutionSafetyError("scrape_target_mismatch")

    scraped_at = _validate_scrape_samples(
        samples=up_samples,
        target_instance=target_instance,
        evaluation_time=timestamp,
    )

    request_samples = _query_samples(
        prometheus_client=prometheus_client,
        query=f"timestamp({requests})",
        evaluation_time=timestamp,
    )

    _validate_scrape_samples(
        samples=request_samples,
        target_instance=target_instance,
        evaluation_time=timestamp,
        expected_scrape=scraped_at,
    )

    latency_samples = _query_samples(
        prometheus_client=prometheus_client,
        query=f"timestamp({latency})",
        evaluation_time=timestamp,
    )

    _validate_scrape_samples(
        samples=latency_samples,
        target_instance=target_instance,
        evaluation_time=timestamp,
        expected_scrape=scraped_at,
    )

    minimum_sample_counts = []

    for metric, timestamp_samples in (
        (up, up_samples),
        (requests, request_samples),
        (latency, latency_samples),
    ):
        count_samples = _query_samples(
            prometheus_client=prometheus_client,
            query=f"count_over_time({metric}[1m])",
            evaluation_time=timestamp,
        )

        minimum_sample_counts.append(
            _validate_sample_counts(
                timestamp_samples=timestamp_samples,
                count_samples=count_samples,
            ),
        )

    availability_query = f"min_over_time({up}[1m])"

    request_rate_query = f"sum(rate({requests}[1m]))"

    error_rate_query = (
        f"100 * (sum(rate({error_requests}[1m]))"
        f" or 0 * {request_rate_query})"
        f" / {request_rate_query}"
    )

    latency_query = f"histogram_quantile(0.95, sum by (le) (rate({latency}[1m])))"

    availability = _collect_measurement(
        prometheus_client=prometheus_client,
        query=availability_query,
        evaluation_time=timestamp,
        expected_labels=up_samples[0].labels,
        label_error="scrape_target_mismatch",
    )

    request_rate = _collect_measurement(
        prometheus_client=prometheus_client,
        query=request_rate_query,
        evaluation_time=timestamp,
        expected_labels={},
        label_error="invalid_recovery_metrics",
    )

    error_rate_percent = _collect_measurement(
        prometheus_client=prometheus_client,
        query=error_rate_query,
        evaluation_time=timestamp,
        expected_labels={},
        label_error="invalid_recovery_metrics",
    )

    p95_latency_seconds = _collect_measurement(
        prometheus_client=prometheus_client,
        query=latency_query,
        evaluation_time=timestamp,
        expected_labels={},
        label_error="invalid_recovery_metrics",
    )

    if availability not in (0.0, 1.0) or error_rate_percent > 100:
        raise ExecutionSafetyError("invalid_recovery_metrics")

    return RecoveryMetricsEvidence(
        evaluation_time=evaluation_time,
        scraped_at=datetime.fromtimestamp(
            scraped_at,
            tz=UTC,
        ),
        target_instance=target_instance,
        minimum_sample_count=min(minimum_sample_counts),
        availability=availability,
        request_rate=request_rate,
        error_rate_percent=error_rate_percent,
        p95_latency_seconds=p95_latency_seconds,
    )
