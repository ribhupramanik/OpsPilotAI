from dataclasses import dataclass
from typing import Literal

from app.observability.metrics import OperationalMetricsSnapshot

MINIMUM_REQUEST_RATE = 0.2

HIGH_ERROR_RATE = 10.0
CRITICAL_ERROR_RATE = 50.0

HIGH_LATENCY = 0.5
CRITICAL_LATENCY = 1.0

METRIC_FIELDS = (
    "availability",
    "request_rate",
    "error_rate_percent",
    "p95_latency_seconds",
)


@dataclass(frozen=True, slots=True)
class IncidentCandidate:
    kind: str
    severity: Literal["high", "critical"]
    metric: str
    observed_value: float
    threshold: float


@dataclass(frozen=True, slots=True)
class DetectionResult:
    service_name: str
    evaluation_time: float
    status: Literal[
        "healthy",
        "incident",
        "insufficient_evidence",
    ]
    findings: tuple[IncidentCandidate, ...]
    unavailable_metrics: tuple[str, ...]
    traffic_sufficient: bool


class IncidentDetector:
    def detect(
        self,
        snapshot: OperationalMetricsSnapshot,
    ) -> DetectionResult:
        unavailable_metrics = tuple(
            field for field in METRIC_FIELDS if getattr(snapshot, field) is None
        )

        traffic_sufficient = (
            snapshot.request_rate is not None
            and snapshot.request_rate >= MINIMUM_REQUEST_RATE
        )

        findings: list[IncidentCandidate] = []

        if snapshot.availability == 0.0:
            findings.append(
                IncidentCandidate(
                    kind="target_unavailable",
                    severity="critical",
                    metric="availability",
                    observed_value=0.0,
                    threshold=0.0,
                )
            )

        elif traffic_sufficient:
            policies = (
                (
                    "elevated_error_rate",
                    "error_rate_percent",
                    snapshot.error_rate_percent,
                    HIGH_ERROR_RATE,
                    CRITICAL_ERROR_RATE,
                ),
                (
                    "high_latency",
                    "p95_latency_seconds",
                    snapshot.p95_latency_seconds,
                    HIGH_LATENCY,
                    CRITICAL_LATENCY,
                ),
            )

            for kind, metric, value, high, critical in policies:
                if value is None or value < high:
                    continue

                is_critical = value >= critical

                findings.append(
                    IncidentCandidate(
                        kind=kind,
                        severity=("critical" if is_critical else "high"),
                        metric=metric,
                        observed_value=value,
                        threshold=(critical if is_critical else high),
                    )
                )

        if findings:
            status = "incident"

        elif unavailable_metrics or not traffic_sufficient:
            status = "insufficient_evidence"

        else:
            status = "healthy"

        return DetectionResult(
            service_name=snapshot.service_name,
            evaluation_time=snapshot.evaluation_time,
            status=status,
            findings=tuple(findings),
            unavailable_metrics=unavailable_metrics,
            traffic_sufficient=traffic_sufficient,
        )
