from app.agents.schemas import IncidentContext
from app.remediation.execution_safety import (
    FAULT_INCIDENT_COMPATIBILITY,
)
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
    FaultStateError,
)


def capture_fault_state(
    *,
    fault_client: FaultControlClient | None,
) -> FaultState | None:
    if fault_client is None:
        return None

    try:
        return FaultState.model_validate(
            fault_client.get_state(),
        )

    except (FaultStateError, ValueError):
        return None


def select_stable_fault(
    *,
    context: IncidentContext,
    before: FaultState | None,
    after: FaultState | None,
) -> FaultState | None:
    if before is None or after is None:
        return None

    try:
        before = FaultState.model_validate(before)
        after = FaultState.model_validate(after)

    except ValueError:
        return None

    if (
        context.service_name != "demo-api"
        or before != after
        or before.changed_at > context.first_observed_at
        or FAULT_INCIDENT_COMPATIBILITY.get(before.mode) != context.incident_kind
    ):
        return None

    return before
