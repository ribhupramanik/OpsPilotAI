from dataclasses import dataclass

from app.observability.prometheus import (
    PrometheusClient,
    PrometheusQueryError,
)

SERVICE_NAME = "demo-api"
METRIC_LOOKBACK_SECONDS = 60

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

METRIC_QUERIES = {
    "availability": AVAILABILITY_QUERY,
    "request_rate": REQUEST_RATE_QUERY,
    "error_rate_percent": ERROR_RATE_QUERY,
    "p95_latency_seconds": LATENCY_QUERY,
}


@dataclass(frozen=True, slots=True)
class OperationalMetricsSnapshot:
    service_name: str
    evaluation_time: float
    availability: float | None
    request_rate: float | None
    error_rate_percent: float | None
    p95_latency_seconds: float | None
    unavailable: dict[str, str]


class MetricsCollector:
    def __init__(
        self,
        prometheus_client: PrometheusClient,
    ) -> None:
        self._prometheus_client = prometheus_client

    def collect(
        self,
        *,
        evaluation_time: float,
    ) -> OperationalMetricsSnapshot:
        measurements: dict[str, float | None] = {}
        unavailable: dict[str, str] = {}

        for field, query in METRIC_QUERIES.items():
            value, reason = self._collect_metric(
                field,
                query,
                evaluation_time,
            )

            measurements[field] = value

            if reason is not None:
                unavailable[field] = reason

        return OperationalMetricsSnapshot(
            service_name=SERVICE_NAME,
            evaluation_time=evaluation_time,
            availability=measurements["availability"],
            request_rate=measurements["request_rate"],
            error_rate_percent=measurements["error_rate_percent"],
            p95_latency_seconds=measurements["p95_latency_seconds"],
            unavailable=unavailable,
        )

    def _collect_metric(
        self,
        field: str,
        query: str,
        evaluation_time: float,
    ) -> tuple[float | None, str | None]:
        try:
            samples = self._prometheus_client.query_instant(
                query,
                evaluation_time=evaluation_time,
            )

        except PrometheusQueryError:
            return None, "query_failed"

        if not samples:
            return None, "no_data"

        if len(samples) != 1:
            return None, "ambiguous"

        value = samples[0].value

        if value is None:
            return None, "non_finite"

        if (
            value < 0
            or (field == "availability" and value not in (0.0, 1.0))
            or (field == "error_rate_percent" and value > 100)
        ):
            return None, "out_of_range"

        return value, None
