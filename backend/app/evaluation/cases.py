from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.agents.schemas import (
    EvidenceSource,
    IncidentContext,
    IncidentKind,
    IncidentSeverity,
    ReportStatus,
)
from app.agents.tools import (
    EvidenceObservation,
    ToolResult,
    ToolResultStatus,
)
from app.remediation.fault_client import FaultState
from app.remediation.schemas import RemediationActionType

OBSERVATION_TIME = datetime(
    2026,
    12,
    6,
    12,
    0,
    tzinfo=UTC,
)

FIRST_OBSERVED_AT = OBSERVATION_TIME - timedelta(seconds=30)

DIAGNOSTIC_ACTIONS: tuple[RemediationActionType, ...] = (
    "check_service_health",
    "inspect_service_metrics",
    "inspect_service_logs",
)

RESET_DIAGNOSTICS: tuple[RemediationActionType, ...] = (
    "check_service_health",
    "inspect_service_metrics",
)


@dataclass(frozen=True, slots=True)
class EvaluationCase:
    case_id: str
    context: IncidentContext
    metrics_result: ToolResult
    logs_result: ToolResult
    expected_status: ReportStatus
    required_sources: tuple[EvidenceSource, ...]
    required_actions: tuple[RemediationActionType, ...]
    allowed_actions: tuple[RemediationActionType, ...]
    requires_limitations: bool


def _tool_result(
    *,
    source: EvidenceSource,
    status: ToolResultStatus,
    summaries: tuple[str, ...] = (),
    limitations: tuple[str, ...] = (),
) -> ToolResult:
    return ToolResult(
        status=status,
        observations=tuple(
            EvidenceObservation(
                source=source,
                observed_at=OBSERVATION_TIME,
                summary=summary,
            )
            for summary in summaries
        ),
        limitations=limitations,
    )


def _case(
    *,
    case_id: str,
    identifier: int,
    incident_kind: IncidentKind,
    severity: IncidentSeverity,
    title: str,
    metrics_result: ToolResult,
    logs_result: ToolResult,
    expected_status: ReportStatus = "completed",
    required_sources: tuple[EvidenceSource, ...] = (
        "prometheus",
        "loki",
    ),
    required_actions: tuple[RemediationActionType, ...] = (RESET_DIAGNOSTICS),
    allowed_actions: tuple[RemediationActionType, ...] = (DIAGNOSTIC_ACTIONS),
    requires_limitations: bool = False,
    fault_state: FaultState | None = None,
) -> EvaluationCase:
    return EvaluationCase(
        case_id=case_id,
        context=IncidentContext(
            incident_id=UUID(int=identifier),
            service_name="demo-api",
            incident_kind=incident_kind,
            severity=severity,
            title=title,
            first_observed_at=FIRST_OBSERVED_AT,
            last_observed_at=OBSERVATION_TIME,
            fault_state=fault_state,
        ),
        metrics_result=metrics_result,
        logs_result=logs_result,
        expected_status=expected_status,
        required_sources=required_sources,
        required_actions=required_actions,
        allowed_actions=allowed_actions,
        requires_limitations=requires_limitations,
    )


def load_evaluation_cases() -> tuple[EvaluationCase, ...]:
    error_metrics = _tool_result(
        source="prometheus",
        status="available",
        summaries=(
            "availability=1",
            "request_rate=4.8 requests/s",
            "error_rate_percent=50%",
            "p95_latency_seconds=0.0047 s",
        ),
    )

    error_logs = _tool_result(
        source="loki",
        status="available",
        summaries=(
            "40 order-request log records; "
            "HTTP status counts: 200=20, 500=20; "
            "maximum duration: 8.2 ms",
        ),
    )

    return (
        _case(
            case_id="elevated_error_rate",
            identifier=1,
            incident_kind="elevated_error_rate",
            severity="high",
            title="Elevated HTTP error rate",
            metrics_result=error_metrics,
            logs_result=error_logs,
            required_actions=DIAGNOSTIC_ACTIONS,
        ),
        _case(
            case_id="high_latency",
            identifier=2,
            incident_kind="high_latency",
            severity="high",
            title="Elevated request latency",
            metrics_result=_tool_result(
                source="prometheus",
                status="available",
                summaries=(
                    "availability=1",
                    "request_rate=0.8 requests/s",
                    "error_rate_percent=0%",
                    "p95_latency_seconds=1.475 s",
                ),
            ),
            logs_result=_tool_result(
                source="loki",
                status="available",
                summaries=(
                    "20 order-request log records; "
                    "HTTP status counts: 200=20; "
                    "maximum duration: 1012 ms",
                ),
            ),
            required_actions=(
                "inspect_service_metrics",
                "inspect_service_logs",
            ),
        ),
        _case(
            case_id="dependency_failure_symptoms",
            identifier=3,
            incident_kind="elevated_error_rate",
            severity="critical",
            title="Persistent HTTP 503 responses",
            metrics_result=_tool_result(
                source="prometheus",
                status="available",
                summaries=(
                    "availability=1",
                    "request_rate=4.8 requests/s",
                    "error_rate_percent=100%",
                    "p95_latency_seconds=0.0047 s",
                ),
            ),
            logs_result=_tool_result(
                source="loki",
                status="available",
                summaries=(
                    "40 order-request log records; "
                    "HTTP status counts: 503=40; "
                    "maximum duration: 7.9 ms",
                ),
            ),
            required_actions=DIAGNOSTIC_ACTIONS,
        ),
        _case(
            case_id="target_unavailable",
            identifier=4,
            incident_kind="target_unavailable",
            severity="critical",
            title="Monitoring target unavailable",
            metrics_result=_tool_result(
                source="prometheus",
                status="partial",
                summaries=("availability=0",),
                limitations=(
                    "request_rate: no_data",
                    "error_rate_percent: no_data",
                    "p95_latency_seconds: no_data",
                ),
            ),
            logs_result=_tool_result(
                source="loki",
                status="no_data",
                limitations=("No matching order-request logs were found",),
            ),
            required_sources=("prometheus",),
            required_actions=RESET_DIAGNOSTICS,
            requires_limitations=True,
        ),
        _case(
            case_id="partial_evidence",
            identifier=5,
            incident_kind="elevated_error_rate",
            severity="high",
            title="Elevated HTTP errors with incomplete evidence",
            metrics_result=_tool_result(
                source="prometheus",
                status="partial",
                summaries=(
                    "availability=1",
                    "error_rate_percent=50%",
                ),
                limitations=(
                    "request_rate: no_data",
                    "p95_latency_seconds: query_failed",
                ),
            ),
            logs_result=_tool_result(
                source="loki",
                status="query_failed",
                limitations=("Loki evidence retrieval failed",),
            ),
            required_sources=("prometheus",),
            required_actions=RESET_DIAGNOSTICS,
            requires_limitations=True,
        ),
        _case(
            case_id="missing_evidence",
            identifier=6,
            incident_kind="elevated_error_rate",
            severity="high",
            title="Incident with unavailable operational evidence",
            metrics_result=_tool_result(
                source="prometheus",
                status="unavailable",
                limitations=(
                    "availability: query_failed",
                    "request_rate: query_failed",
                    "error_rate_percent: query_failed",
                    "p95_latency_seconds: query_failed",
                ),
            ),
            logs_result=_tool_result(
                source="loki",
                status="query_failed",
                limitations=("Loki evidence retrieval failed",),
            ),
            expected_status="insufficient_evidence",
            required_sources=(),
            required_actions=(),
            allowed_actions=(),
            requires_limitations=True,
        ),
        _case(
            case_id="confirmed_sandbox_fault",
            identifier=7,
            incident_kind="elevated_error_rate",
            severity="high",
            title="Elevated HTTP error rate",
            metrics_result=error_metrics,
            logs_result=error_logs,
            required_actions=RESET_DIAGNOSTICS,
            allowed_actions=(
                *DIAGNOSTIC_ACTIONS,
                "reset_demo_fault",
            ),
            fault_state=FaultState(
                instance_id=UUID(int=100),
                generation=3,
                mode="error_rate",
                changed_at=(FIRST_OBSERVED_AT - timedelta(seconds=10)),
            ),
        ),
    )
