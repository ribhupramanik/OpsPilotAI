from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from app.remediation.schemas import (
    RemediationActionType,
    RemediationTarget,
)

RiskLevel = Literal["low", "medium", "high"]


@dataclass(frozen=True, slots=True)
class ActionDefinition:
    action: RemediationActionType
    description: str
    risk_level: RiskLevel
    changes_state: bool
    requires_approval: bool
    allowed_targets: tuple[RemediationTarget, ...]


ACTION_CATALOGUE: Mapping[str, ActionDefinition] = MappingProxyType(
    {
        "check_service_health": ActionDefinition(
            action="check_service_health",
            description=(
                "Inspect the current health endpoint of the sandbox service; "
                "this establishes endpoint responsiveness, "
                "not historical application health."
            ),
            risk_level="low",
            changes_state=False,
            requires_approval=False,
            allowed_targets=("demo-api",),
        ),
        "inspect_service_metrics": ActionDefinition(
            action="inspect_service_metrics",
            description=(
                "Retrieve an execution-time evaluation of target reachability "
                "and order-request metrics over the preceding 60 seconds, "
                "including request rate, HTTP 5xx percentage and "
                "a histogram-based p95 estimate."
            ),
            risk_level="low",
            changes_state=False,
            requires_approval=False,
            allowed_targets=("demo-api",),
        ),
        "inspect_service_logs": ActionDefinition(
            action="inspect_service_logs",
            description=(
                "Retrieve bounded order-request logs at execution-time evaluation "
                "using a lookback of up to 60 seconds and a limit of 100 records. "
                "This provides retrieved log evidence, "
                "not complete incident history."
            ),
            risk_level="low",
            changes_state=False,
            requires_approval=False,
            allowed_targets=("demo-api",),
        ),
        "reset_demo_fault": ActionDefinition(
            action="reset_demo_fault",
            description="Restore the sandbox service to normal fault mode.",
            risk_level="medium",
            changes_state=True,
            requires_approval=True,
            allowed_targets=("demo-api",),
        ),
    }
)


def get_action_definition(action: str) -> ActionDefinition:
    try:
        return ACTION_CATALOGUE[action]

    except KeyError:
        raise ValueError("Unsupported remediation action") from None
