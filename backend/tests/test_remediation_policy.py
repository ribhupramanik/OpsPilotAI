from dataclasses import FrozenInstanceError, replace

import pytest
from pydantic import ValidationError

from app.remediation.catalogue import get_action_definition
from app.remediation.policy import (
    PolicyDecision,
    RemediationPolicyEngine,
    RemediationPolicyError,
)
from app.remediation.schemas import (
    RemediationAction,
    RemediationPlan,
)


def make_action(action="check_service_health"):
    return RemediationAction(
        action=action,
        target_service="demo-api",
        reason="Investigate the observed service failure",
        evidence_ids=["E1"],
    )


def make_plan(*actions):
    return RemediationPlan(
        summary="Investigate and recover the sandbox service",
        actions=[make_action(action) for action in actions],
        limitations=["Root cause remains unconfirmed"],
    )


@pytest.mark.parametrize(
    "action",
    [
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
    ],
)
def test_policy_accepts_read_only_actions(action):
    plan = make_plan(action)

    decision = RemediationPolicyEngine().evaluate(plan)

    assert isinstance(decision, PolicyDecision)
    assert decision.risk_level == "low"
    assert decision.changes_state is False
    assert decision.requires_approval is False


def test_policy_accepts_multiple_diagnostic_actions():
    plan = make_plan(
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
    )

    decision = RemediationPolicyEngine().evaluate(plan)

    assert decision.risk_level == "low"
    assert decision.changes_state is False
    assert decision.requires_approval is False


def test_policy_requires_approval_for_state_changing_plan():
    plan = make_plan(
        "check_service_health",
        "inspect_service_metrics",
        "reset_demo_fault",
    )

    decision = RemediationPolicyEngine().evaluate(plan)

    assert decision.risk_level == "medium"
    assert decision.changes_state is True
    assert decision.requires_approval is True


def test_policy_accepts_optional_log_inspection_before_reset():
    plan = make_plan(
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
        "reset_demo_fault",
    )

    decision = RemediationPolicyEngine().evaluate(plan)

    assert decision.risk_level == "medium"
    assert decision.requires_approval is True


def test_policy_accepts_either_diagnostic_order():
    plan = make_plan(
        "inspect_service_metrics",
        "check_service_health",
        "reset_demo_fault",
    )

    decision = RemediationPolicyEngine().evaluate(plan)

    assert decision.requires_approval is True


@pytest.mark.parametrize(
    "actions",
    [
        ("reset_demo_fault",),
        ("check_service_health", "reset_demo_fault"),
        ("inspect_service_metrics", "reset_demo_fault"),
        ("inspect_service_logs", "reset_demo_fault"),
    ],
)
def test_policy_rejects_reset_without_required_diagnostics(actions):
    plan = make_plan(*actions)

    with pytest.raises(
        RemediationPolicyError,
        match="Required diagnostics missing",
    ):
        RemediationPolicyEngine().evaluate(plan)


@pytest.mark.parametrize(
    "actions",
    [
        (
            "reset_demo_fault",
            "check_service_health",
            "inspect_service_metrics",
        ),
        (
            "check_service_health",
            "reset_demo_fault",
            "inspect_service_metrics",
        ),
        (
            "check_service_health",
            "inspect_service_metrics",
            "reset_demo_fault",
            "inspect_service_logs",
        ),
    ],
)
def test_policy_requires_reset_to_be_last(actions):
    plan = make_plan(*actions)

    with pytest.raises(
        RemediationPolicyError,
        match="State-changing action must be last",
    ):
        RemediationPolicyEngine().evaluate(plan)


def test_policy_decision_is_immutable():
    plan = make_plan(
        "check_service_health",
        "inspect_service_metrics",
        "reset_demo_fault",
    )

    decision = RemediationPolicyEngine().evaluate(plan)

    with pytest.raises(FrozenInstanceError):
        decision.requires_approval = False


def test_policy_rejects_mutated_action_type():
    plan = make_plan("check_service_health")

    plan.actions[0].action = "execute_shell_command"

    with pytest.raises(ValidationError):
        RemediationPolicyEngine().evaluate(plan)


def test_policy_rejects_mutated_target_service():
    plan = make_plan("check_service_health")

    plan.actions[0].target_service = "production-api"

    with pytest.raises(ValidationError):
        RemediationPolicyEngine().evaluate(plan)


def test_policy_rejects_mutated_empty_action_list():
    plan = make_plan("check_service_health")

    plan.actions.clear()

    with pytest.raises(ValidationError):
        RemediationPolicyEngine().evaluate(plan)


def test_policy_rejects_mutated_duplicate_actions():
    plan = make_plan("check_service_health")

    plan.actions.append(make_action("check_service_health"))

    with pytest.raises(ValidationError):
        RemediationPolicyEngine().evaluate(plan)


def test_policy_rejects_target_not_allowed_by_catalogue(monkeypatch):
    definition = replace(
        get_action_definition("check_service_health"),
        allowed_targets=(),
    )

    monkeypatch.setattr(
        "app.remediation.policy.get_action_definition",
        lambda action: definition,
    )

    plan = make_plan("check_service_health")

    with pytest.raises(
        RemediationPolicyError,
        match="Target service not allowed",
    ):
        RemediationPolicyEngine().evaluate(plan)


def test_policy_rejects_state_change_without_approval(monkeypatch):
    definition = replace(
        get_action_definition("reset_demo_fault"),
        requires_approval=False,
    )

    def lookup(action):
        if action == "reset_demo_fault":
            return definition

        return get_action_definition(action)

    monkeypatch.setattr(
        "app.remediation.policy.get_action_definition",
        lookup,
    )

    plan = make_plan(
        "check_service_health",
        "inspect_service_metrics",
        "reset_demo_fault",
    )

    with pytest.raises(
        RemediationPolicyError,
        match="State-changing action requires approval",
    ):
        RemediationPolicyEngine().evaluate(plan)
