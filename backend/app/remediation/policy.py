from dataclasses import dataclass

from app.remediation.catalogue import (
    RiskLevel,
    get_action_definition,
)
from app.remediation.schemas import RemediationPlan

RISK_ORDER = {
    "low": 0,
    "medium": 1,
    "high": 2,
}

REQUIRED_RESET_DIAGNOSTICS = frozenset(
    {
        "check_service_health",
        "inspect_service_metrics",
    }
)


class RemediationPolicyError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    risk_level: RiskLevel
    changes_state: bool
    requires_approval: bool


class RemediationPolicyEngine:
    def evaluate(
        self,
        plan: RemediationPlan,
    ) -> PolicyDecision:
        validated_plan = RemediationPlan.model_validate(plan.model_dump(warnings=False))

        definitions = [
            get_action_definition(action.action) for action in validated_plan.actions
        ]

        completed_prerequisites = set()

        for index, (action, definition) in enumerate(
            zip(validated_plan.actions, definitions, strict=True)
        ):
            if action.target_service not in definition.allowed_targets:
                raise RemediationPolicyError("Target service not allowed")

            if definition.changes_state:
                if not definition.requires_approval:
                    raise RemediationPolicyError(
                        "State-changing action requires approval"
                    )

                if index != len(validated_plan.actions) - 1:
                    raise RemediationPolicyError("State-changing action must be last")

            if action.action == "reset_demo_fault":
                required = {
                    (diagnostic, action.target_service)
                    for diagnostic in REQUIRED_RESET_DIAGNOSTICS
                }

                if not required.issubset(completed_prerequisites):
                    raise RemediationPolicyError("Required diagnostics missing")

            completed_prerequisites.add((action.action, action.target_service))

        return PolicyDecision(
            risk_level=max(
                (definition.risk_level for definition in definitions),
                key=RISK_ORDER.__getitem__,
            ),
            changes_state=any(definition.changes_state for definition in definitions),
            requires_approval=any(
                definition.requires_approval for definition in definitions
            ),
        )
