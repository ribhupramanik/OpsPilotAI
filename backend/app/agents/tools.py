import json
import sys
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from app.agents.schemas import EvidenceSource, IncidentContext
from app.monitoring.cycle import (
    LOG_LIMIT,
    LOG_QUERY,
    LOG_WINDOW_SECONDS,
    NANOSECONDS_PER_SECOND,
)
from app.observability.loki import (
    LokiClient,
    LokiLogEntry,
    LokiQueryError,
)
from app.observability.metrics import MetricsCollector

ToolResultStatus = Literal[
    "available",
    "partial",
    "unavailable",
    "no_data",
    "query_failed",
    "possibly_truncated",
]

SUPPORTED_SERVICE = "demo-api"

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

METRIC_UNITS = {
    "availability": "",
    "request_rate": " requests/s",
    "error_rate_percent": "%",
    "p95_latency_seconds": " s",
}

METRIC_SCOPES = {
    "availability": "target reachability at observation time",
    "request_rate": ("estimated order-request rate over preceding 60 seconds"),
    "error_rate_percent": ("estimated HTTP 5xx percentage over preceding 60 seconds"),
    "p95_latency_seconds": (
        "histogram-based estimated order-request p95 over preceding 60 seconds"
    ),
}

ALLOWED_UNAVAILABLE_REASONS = frozenset(
    {
        "query_failed",
        "no_data",
        "ambiguous",
        "non_finite",
        "out_of_range",
    }
)


@dataclass(frozen=True, slots=True)
class EvidenceObservation:
    source: EvidenceSource
    observed_at: datetime
    summary: str


@dataclass(frozen=True, slots=True)
class ToolResult:
    status: ToolResultStatus
    observations: tuple[EvidenceObservation, ...]
    limitations: tuple[str, ...]


class InvestigationTools:
    def __init__(
        self,
        *,
        metrics_collector: MetricsCollector,
        loki_client: LokiClient,
    ) -> None:
        self._metrics_collector = metrics_collector
        self._loki_client = loki_client

    def get_metrics(
        self,
        context: IncidentContext,
    ) -> ToolResult:
        self._validate_service(context)

        evaluation_time = context.last_observed_at.timestamp()

        snapshot = self._metrics_collector.collect(
            evaluation_time=evaluation_time,
        )

        if (
            snapshot.service_name != context.service_name
            or snapshot.evaluation_time != evaluation_time
        ):
            raise ValueError("Snapshot does not match incident context")

        observations = []
        limitations = []

        for metric, unit in METRIC_UNITS.items():
            value = getattr(snapshot, metric)

            if value is None:
                reason = snapshot.unavailable.get(
                    metric,
                    "no_data",
                )

                if reason not in ALLOWED_UNAVAILABLE_REASONS:
                    reason = "unknown"

                limitations.append(f"{metric}: {reason}")

                continue

            observations.append(
                EvidenceObservation(
                    source="prometheus",
                    observed_at=context.last_observed_at,
                    summary=(f"{metric}={value:g}{unit}; {METRIC_SCOPES[metric]}"),
                )
            )

        if not observations:
            status = "unavailable"

        elif limitations:
            status = "partial"

        else:
            status = "available"

        return ToolResult(
            status=status,
            observations=tuple(observations),
            limitations=tuple(limitations),
        )

    def get_logs(
        self,
        context: IncidentContext,
    ) -> ToolResult:
        result = self.get_logs_at(
            target_service=context.service_name,
            evaluation_time=context.last_observed_at,
        )

        scope = (
            f"lookback: up to {LOG_WINDOW_SECONDS} seconds; "
            f"retrieval limit: {LOG_LIMIT} records; "
            "not an incident-wide request count"
        )

        if result.status == "possibly_truncated":
            scope += "; retrieval may be truncated"

        return replace(
            result,
            observations=tuple(
                replace(
                    observation,
                    summary=f"{observation.summary}; {scope}",
                )
                for observation in result.observations
            ),
        )

    def get_logs_at(
        self,
        *,
        target_service: str,
        evaluation_time: datetime,
    ) -> ToolResult:
        if target_service != SUPPORTED_SERVICE:
            raise ValueError("Unsupported investigation service")

        if evaluation_time.tzinfo is None or evaluation_time.utcoffset() is None:
            raise ValueError("Invalid investigation observation timestamp")

        end_ns = (evaluation_time - EPOCH) // timedelta(microseconds=1) * 1000

        if end_ns <= 0:
            raise ValueError("Invalid investigation observation timestamp")

        start_ns = max(
            0,
            end_ns - LOG_WINDOW_SECONDS * NANOSECONDS_PER_SECOND,
        )

        try:
            logs = self._loki_client.query_range(
                LOG_QUERY,
                start_ns=start_ns,
                end_ns=end_ns,
                limit=LOG_LIMIT,
                direction="backward",
            )

        except LokiQueryError:
            return ToolResult(
                status="query_failed",
                observations=(),
                limitations=("Loki evidence retrieval failed",),
            )

        if not logs:
            return ToolResult(
                status="no_data",
                observations=(),
                limitations=("No matching order-request logs were found",),
            )

        limitations = []
        status_counts: Counter[int] = Counter()
        durations = []
        invalid_records = 0

        for log in logs[:LOG_LIMIT]:
            measurement = self._extract_log_measurement(
                log,
                start_ns=start_ns,
                end_ns=end_ns,
            )

            if measurement is None:
                invalid_records += 1
                continue

            status_code, duration_ms = measurement

            status_counts[status_code] += 1
            durations.append(duration_ms)

        if invalid_records:
            limitations.append(f"{invalid_records} invalid log records excluded")

        possibly_truncated = len(logs) >= LOG_LIMIT

        if possibly_truncated:
            limitations.append(
                "Log retrieval limit reached; additional records may exist"
            )

        if not durations:
            return ToolResult(
                status="unavailable",
                observations=(),
                limitations=tuple(limitations),
            )

        status_summary = ", ".join(
            f"{status_code}={count}"
            for status_code, count in sorted(status_counts.items())
        )

        summary = (
            f"{len(durations)} order-request log records; "
            f"HTTP status counts: {status_summary}; "
            f"maximum duration: {max(durations):g} ms"
        )

        observation = EvidenceObservation(
            source="loki",
            observed_at=evaluation_time,
            summary=summary,
        )

        if possibly_truncated:
            status = "possibly_truncated"

        elif limitations:
            status = "partial"

        else:
            status = "available"

        return ToolResult(
            status=status,
            observations=(observation,),
            limitations=tuple(limitations),
        )

    @staticmethod
    def _validate_service(
        context: IncidentContext,
    ) -> None:
        if context.service_name != SUPPORTED_SERVICE:
            raise ValueError("Unsupported investigation service")

    @staticmethod
    def _extract_log_measurement(
        log: LokiLogEntry,
        *,
        start_ns: int,
        end_ns: int,
    ) -> tuple[int, float] | None:
        if (
            not start_ns <= log.timestamp_ns < end_ns
            or log.labels.get("service") != SUPPORTED_SERVICE
            or log.labels.get("environment") != "sandbox"
        ):
            return None

        try:
            payload = json.loads(log.line)

        except (ValueError, RecursionError):
            return None

        if not isinstance(payload, dict):
            return None

        status_code = payload.get("status_code")
        duration_ms = payload.get("duration_ms")

        if (
            type(status_code) is not int
            or not 100 <= status_code <= 599
            or type(duration_ms) not in (int, float)
            or not 0 <= duration_ms <= sys.float_info.max
        ):
            return None

        return status_code, float(duration_ms)
