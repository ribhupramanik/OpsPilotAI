from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite
from sys import float_info

from app.observability.metrics import MetricsCollector
from app.observability.prometheus import (
    PrometheusClient,
    PrometheusQueryError,
    PrometheusSample,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import FaultState

MAX_SCRAPE_AGE = timedelta(seconds=15)
MIN_FAULT_AGE = timedelta(seconds=75)
MIN_SERIES_SAMPLES = 8
MIN_REQUEST_RATE = 0.2
MIN_ERROR_RATE_PERCENT = 10.0
MIN_P95_LATENCY_SECONDS = 0.5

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


@dataclass(frozen=True, slots=True)
class ResetEvidence:
    fault: FaultState
    evaluation_time: datetime
    scraped_at: datetime
    target_instance: str
    minimum_sample_count: int
    availability: float
    request_rate: float
    error_rate_percent: float
    p95_latency_seconds: float


def _is_finite_number(value: object) -> bool:
    return type(value) in (int, float) and isfinite(value)


def _is_aware_datetime(value: datetime) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _query_samples(
    *,
    prometheus_client: PrometheusClient,
    query: str,
    evaluation_time: float,
) -> list[PrometheusSample]:
    try:
        samples = prometheus_client.query_instant(
            query,
            evaluation_time=evaluation_time,
        )

    except PrometheusQueryError:
        raise ExecutionSafetyError("scrape_query_failed") from None

    if not samples:
        raise ExecutionSafetyError("scrape_evidence_missing")

    if any(sample.timestamp != evaluation_time for sample in samples):
        raise ExecutionSafetyError("invalid_scrape_evidence")

    return samples


def _series_key(
    sample: PrometheusSample,
) -> tuple[tuple[str, str], ...]:
    return tuple(sorted(sample.labels.items()))


def _validate_scrape_samples(
    *,
    samples: list[PrometheusSample],
    target_instance: str,
    evaluation_time: float,
    expected_scrape: float | None = None,
) -> float:
    scraped_at = expected_scrape
    series_keys = set()

    for sample in samples:
        if (
            sample.labels.get("job") != "demo-api"
            or sample.labels.get("instance") != target_instance
        ):
            raise ExecutionSafetyError("scrape_target_mismatch")

        key = _series_key(sample)

        if key in series_keys:
            raise ExecutionSafetyError("invalid_scrape_evidence")

        series_keys.add(key)

        value = sample.value

        if not _is_finite_number(value):
            raise ExecutionSafetyError("invalid_scrape_evidence")

        if not (0 <= evaluation_time - value <= MAX_SCRAPE_AGE.total_seconds()):
            raise ExecutionSafetyError("scrape_not_fresh")

        if scraped_at is None:
            scraped_at = value

        elif value != scraped_at:
            raise ExecutionSafetyError("scrape_timestamp_mismatch")

    return scraped_at


def _validate_sample_counts(
    *,
    timestamp_samples: list[PrometheusSample],
    count_samples: list[PrometheusSample],
) -> int:
    expected_series = {_series_key(sample) for sample in timestamp_samples}

    observed_series = {_series_key(sample) for sample in count_samples}

    if expected_series != observed_series or len(observed_series) != len(count_samples):
        raise ExecutionSafetyError("metric_window_incomplete")

    counts = []

    for sample in count_samples:
        value = sample.value

        if not _is_finite_number(value) or value < MIN_SERIES_SAMPLES or value % 1 != 0:
            raise ExecutionSafetyError("metric_window_incomplete")

        counts.append(int(value))

    return min(counts)


def collect_reset_evidence(
    *,
    authorized_fault: FaultState,
    metrics_collector: MetricsCollector,
    prometheus_client: PrometheusClient,
    evaluation_time: datetime,
) -> ResetEvidence:
    try:
        fault = FaultState.model_validate(authorized_fault)

    except ValueError:
        raise ExecutionSafetyError("invalid_fault_state") from None

    if fault.mode == "normal":
        raise ExecutionSafetyError("fault_not_active")

    if not _is_aware_datetime(evaluation_time):
        raise ExecutionSafetyError("invalid_evidence_timestamp")

    evaluation_time = evaluation_time.astimezone(UTC)

    evaluation_time = evaluation_time.replace(
        microsecond=(evaluation_time.microsecond // 1000 * 1000),
    )

    if evaluation_time - fault.changed_at < MIN_FAULT_AGE:
        raise ExecutionSafetyError("fault_window_incomplete")

    timestamp = evaluation_time.timestamp()

    up_samples = _query_samples(
        prometheus_client=prometheus_client,
        query=UP_TIMESTAMP_QUERY,
        evaluation_time=timestamp,
    )

    if len(up_samples) != 1:
        raise ExecutionSafetyError("scrape_target_mismatch")

    target_instance = up_samples[0].labels.get("instance")

    if not target_instance:
        raise ExecutionSafetyError("scrape_target_mismatch")

    scraped_at = _validate_scrape_samples(
        samples=up_samples,
        target_instance=target_instance,
        evaluation_time=timestamp,
    )

    request_samples = _query_samples(
        prometheus_client=prometheus_client,
        query=REQUEST_TIMESTAMP_QUERY,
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
        query=LATENCY_TIMESTAMP_QUERY,
        evaluation_time=timestamp,
    )

    _validate_scrape_samples(
        samples=latency_samples,
        target_instance=target_instance,
        evaluation_time=timestamp,
        expected_scrape=scraped_at,
    )

    request_counts = _query_samples(
        prometheus_client=prometheus_client,
        query=REQUEST_COUNT_QUERY,
        evaluation_time=timestamp,
    )

    minimum_request_samples = _validate_sample_counts(
        timestamp_samples=request_samples,
        count_samples=request_counts,
    )

    latency_counts = _query_samples(
        prometheus_client=prometheus_client,
        query=LATENCY_COUNT_QUERY,
        evaluation_time=timestamp,
    )

    minimum_latency_samples = _validate_sample_counts(
        timestamp_samples=latency_samples,
        count_samples=latency_counts,
    )

    snapshot = metrics_collector.collect(
        evaluation_time=timestamp,
    )

    measurements = (
        snapshot.availability,
        snapshot.request_rate,
        snapshot.error_rate_percent,
        snapshot.p95_latency_seconds,
    )

    if (
        snapshot.service_name != "demo-api"
        or snapshot.evaluation_time != timestamp
        or snapshot.unavailable
        or not all(_is_finite_number(value) for value in measurements)
        or snapshot.availability not in (0.0, 1.0)
        or snapshot.request_rate < 0
        or not 0 <= snapshot.error_rate_percent <= 100
        or snapshot.p95_latency_seconds < 0
    ):
        raise ExecutionSafetyError("reset_metrics_unavailable")

    if snapshot.availability != 1.0:
        raise ExecutionSafetyError("target_not_available")

    if snapshot.request_rate < MIN_REQUEST_RATE:
        raise ExecutionSafetyError("insufficient_workload_traffic")

    if fault.mode == "high_latency":
        confirmed = snapshot.p95_latency_seconds >= MIN_P95_LATENCY_SECONDS

    else:
        confirmed = snapshot.error_rate_percent >= MIN_ERROR_RATE_PERCENT

    if not confirmed:
        raise ExecutionSafetyError("fault_not_confirmed")

    return ResetEvidence(
        fault=fault,
        evaluation_time=evaluation_time,
        scraped_at=datetime.fromtimestamp(
            scraped_at,
            tz=UTC,
        ),
        target_instance=target_instance,
        minimum_sample_count=min(
            minimum_request_samples,
            minimum_latency_samples,
        ),
        availability=snapshot.availability,
        request_rate=snapshot.request_rate,
        error_rate_percent=snapshot.error_rate_percent,
        p95_latency_seconds=snapshot.p95_latency_seconds,
    )


def validate_reset_evidence_freshness(
    evidence: ResetEvidence,
    *,
    evaluation_time: datetime,
) -> None:
    if (
        not _is_aware_datetime(evaluation_time)
        or evaluation_time < evidence.evaluation_time
    ):
        raise ExecutionSafetyError("invalid_evidence_timestamp")

    if evaluation_time - evidence.scraped_at > MAX_SCRAPE_AGE:
        raise ExecutionSafetyError("reset_evidence_expired")


def _is_valid_measurement(value: object) -> bool:
    return type(value) in (int, float) and 0 <= value <= float_info.max


def validate_reset_intent_evidence(
    *,
    started_at: datetime,
    evidence: ResetEvidence,
    intended_at: datetime,
) -> FaultState:
    try:
        fault = FaultState.model_validate(
            evidence.fault,
        )

    except ValueError:
        raise ExecutionSafetyError("invalid_reset_intent_evidence") from None

    timestamps = (
        started_at,
        evidence.evaluation_time,
        evidence.scraped_at,
        intended_at,
    )

    measurements = (
        evidence.availability,
        evidence.request_rate,
        evidence.error_rate_percent,
        evidence.p95_latency_seconds,
    )

    if (
        fault.mode == "normal"
        or not 0 < fault.generation <= 2**63 - 1
        or not all(_is_aware_datetime(timestamp) for timestamp in timestamps)
        or not (started_at <= evidence.evaluation_time <= intended_at)
        or not (fault.changed_at <= evidence.scraped_at <= evidence.evaluation_time)
        or evidence.evaluation_time - fault.changed_at < MIN_FAULT_AGE
        or not isinstance(evidence.target_instance, str)
        or not evidence.target_instance.strip()
        or evidence.target_instance != evidence.target_instance.strip()
        or not evidence.target_instance.isprintable()
        or type(evidence.minimum_sample_count) is not int
        or evidence.minimum_sample_count < MIN_SERIES_SAMPLES
        or not all(_is_valid_measurement(value) for value in measurements)
        or evidence.availability != 1.0
        or evidence.request_rate < MIN_REQUEST_RATE
        or evidence.error_rate_percent > 100
    ):
        raise ExecutionSafetyError("invalid_reset_intent_evidence")

    if fault.mode == "high_latency":
        confirmed = evidence.p95_latency_seconds >= MIN_P95_LATENCY_SECONDS

    else:
        confirmed = evidence.error_rate_percent >= MIN_ERROR_RATE_PERCENT

    if not confirmed:
        raise ExecutionSafetyError("invalid_reset_intent_evidence")

    validate_reset_evidence_freshness(
        evidence,
        evaluation_time=intended_at,
    )

    return fault
