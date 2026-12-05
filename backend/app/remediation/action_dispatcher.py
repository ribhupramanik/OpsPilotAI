from collections.abc import Callable
from datetime import datetime

import httpx

from app.agents.tools import InvestigationTools
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient
from app.remediation.action_handlers import (
    check_service_health,
    inspect_service_logs,
    inspect_service_metrics,
)
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
)
from app.remediation.recovery_evidence import RecoveryEvidence
from app.remediation.recovery_verifier import verify_recovery
from app.remediation.reset_evidence import (
    ResetEvidence,
    collect_reset_evidence,
)
from app.remediation.schemas import RemediationAction


class ActionDispatcher:
    def __init__(
        self,
        *,
        demo_http: httpx.Client,
        metrics_collector: MetricsCollector,
        investigation_tools: InvestigationTools,
        fault_client: FaultControlClient,
        prometheus_client: PrometheusClient,
    ) -> None:
        self._demo_http = demo_http
        self._metrics_collector = metrics_collector
        self._investigation_tools = investigation_tools
        self._fault_client = fault_client
        self._prometheus_client = prometheus_client

    def get_fault_state(self) -> FaultState:
        return self._fault_client.get_state()

    def collect_reset_evidence(
        self,
        *,
        authorized_fault: FaultState,
        evaluation_time: datetime,
    ) -> ResetEvidence:
        return collect_reset_evidence(
            authorized_fault=authorized_fault,
            metrics_collector=self._metrics_collector,
            prometheus_client=self._prometheus_client,
            evaluation_time=evaluation_time,
        )

    def verify_recovery(
        self,
        *,
        reset_evidence: ResetEvidence,
        acknowledged_fault: FaultState,
        acknowledgement_received_at: datetime,
        clock: Callable[[], datetime],
    ) -> RecoveryEvidence:
        return verify_recovery(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            acknowledgement_received_at=acknowledgement_received_at,
            fault_client=self._fault_client,
            demo_http=self._demo_http,
            prometheus_client=self._prometheus_client,
            clock=clock,
        )

    def execute(
        self,
        action: RemediationAction,
        *,
        evaluation_time: datetime,
        expected_fault: FaultState | None = None,
    ) -> dict:
        action = RemediationAction.model_validate(
            action.model_dump(warnings=False),
        )

        if action.action == "check_service_health":
            return check_service_health(
                demo_http=self._demo_http,
                target_service=action.target_service,
            )

        if action.action == "inspect_service_metrics":
            return inspect_service_metrics(
                metrics_collector=self._metrics_collector,
                target_service=action.target_service,
                evaluation_time=evaluation_time,
            )

        if action.action == "inspect_service_logs":
            return inspect_service_logs(
                investigation_tools=self._investigation_tools,
                target_service=action.target_service,
                evaluation_time=evaluation_time,
            )

        if expected_fault is None:
            return {
                "action": "reset_demo_fault",
                "status": "blocked",
                "error_code": "reset_context_required",
                "details": {
                    "service_name": action.target_service,
                },
            }

        return self._fault_client.reset_demo_fault(
            expected_state=expected_fault,
        )
