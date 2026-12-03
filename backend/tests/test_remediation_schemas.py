from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.remediation.schemas import (
    RemediationAction,
    RemediationPlan,
    RemediationProposal,
)


def make_action(**overrides):
    values = {
        "action": "check_service_health",
        "target_service": "demo-api",
        "reason": "Verify service health during the incident",
        "evidence_ids": ["E1"],
    }

    values.update(overrides)

    return RemediationAction(**values)


@pytest.mark.parametrize(
    "action",
    [
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
        "reset_demo_fault",
    ],
)
def test_remediation_action_accepts_supported_actions(action):
    result = make_action(action=action)

    assert result.action == action
    assert result.target_service == "demo-api"
    assert result.evidence_ids == ["E1"]


@pytest.mark.parametrize(
    "action",
    [
        "execute_shell_command",
        "delete_database",
        "restart_container",
        "unknown_action",
    ],
)
def test_remediation_action_rejects_unsupported_actions(action):
    with pytest.raises(ValidationError):
        make_action(action=action)


@pytest.mark.parametrize(
    "target_service",
    [
        "",
        " ",
        "production-api",
        "postgres",
        "redis",
    ],
)
def test_remediation_action_rejects_unsupported_targets(
    target_service,
):
    with pytest.raises(ValidationError):
        make_action(target_service=target_service)


@pytest.mark.parametrize("reason", ["", " ", "x" * 2001])
def test_remediation_action_requires_valid_reason(reason):
    with pytest.raises(ValidationError):
        make_action(reason=reason)


@pytest.mark.parametrize(
    "evidence_ids",
    [
        [],
        ["E0"],
        ["E-1"],
        ["unknown"],
        ["E1", "E1"],
    ],
)
def test_remediation_action_rejects_invalid_evidence_ids(
    evidence_ids,
):
    with pytest.raises(ValidationError):
        make_action(evidence_ids=evidence_ids)


@pytest.mark.parametrize(
    "extra_field",
    [
        "command",
        "parameters",
        "approved",
        "risk_level",
        "requires_approval",
        "investigation_id",
    ],
)
def test_remediation_action_rejects_unexpected_fields(
    extra_field,
):
    with pytest.raises(ValidationError):
        make_action(**{extra_field: str(uuid4())})


def make_plan(**overrides):
    values = {
        "summary": "Investigate the service and propose recovery actions",
        "actions": [
            make_action(),
        ],
        "limitations": [
            "The underlying root cause remains unconfirmed",
        ],
    }

    values.update(overrides)

    return RemediationPlan(**values)


def test_remediation_plan_accepts_valid_plan():
    result = make_plan()

    assert result.summary == ("Investigate the service and propose recovery actions")
    assert len(result.actions) == 1
    assert isinstance(result.actions[0], RemediationAction)
    assert len(result.limitations) == 1


def test_remediation_plan_preserves_action_order():
    actions = [
        make_action(action="check_service_health"),
        make_action(action="inspect_service_metrics"),
        make_action(action="inspect_service_logs"),
        make_action(action="reset_demo_fault"),
    ]

    result = make_plan(actions=actions)

    assert [action.action for action in result.actions] == [
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
        "reset_demo_fault",
    ]


def test_remediation_plan_requires_at_least_one_action():
    with pytest.raises(ValidationError):
        make_plan(actions=[])


def test_remediation_plan_rejects_excessive_actions():
    with pytest.raises(ValidationError):
        make_plan(actions=[make_action() for _ in range(5)])


def test_remediation_plan_rejects_duplicate_actions():
    with pytest.raises(ValidationError):
        make_plan(
            actions=[
                make_action(),
                make_action(reason="Another health inspection"),
            ]
        )


@pytest.mark.parametrize("summary", ["", " ", "x" * 2001])
def test_remediation_plan_requires_valid_summary(summary):
    with pytest.raises(ValidationError):
        make_plan(summary=summary)


def test_remediation_plan_accepts_empty_limitations():
    result = make_plan(limitations=[])

    assert result.limitations == []


@pytest.mark.parametrize(
    "limitations",
    [
        [""],
        [" "],
        ["x" * 501],
        ["Missing evidence"] * 11,
    ],
)
def test_remediation_plan_rejects_invalid_limitations(limitations):
    with pytest.raises(ValidationError):
        make_plan(limitations=limitations)


def test_remediation_plan_validates_nested_actions():
    with pytest.raises(ValidationError):
        make_plan(
            actions=[
                {
                    "action": "execute_shell_command",
                    "target_service": "demo-api",
                    "reason": "Attempt an unsupported action",
                    "evidence_ids": ["E1"],
                }
            ]
        )


@pytest.mark.parametrize(
    "extra_field",
    [
        "approved",
        "status",
        "risk_level",
        "incident_id",
        "investigation_id",
        "requires_approval",
    ],
)
def test_remediation_plan_rejects_unexpected_fields(extra_field):
    with pytest.raises(ValidationError):
        make_plan(**{extra_field: str(uuid4())})


def test_remediation_proposal_accepts_actionable_proposal():
    proposal = RemediationProposal(
        summary="Inspect current service metrics",
        actions=[
            make_action(action="inspect_service_metrics"),
        ],
        limitations=[],
    )

    assert len(proposal.actions) == 1


def test_remediation_proposal_allows_abstention():
    proposal = RemediationProposal(
        summary="No appropriate remediation action can be proposed",
        actions=[],
        limitations=[
            "Available evidence does not justify an operational action",
        ],
    )

    assert proposal.actions == []
    assert len(proposal.limitations) == 1


def test_remediation_proposal_requires_abstention_limitations():
    with pytest.raises(ValidationError):
        RemediationProposal(
            summary="No appropriate action",
            actions=[],
            limitations=[],
        )


def test_remediation_proposal_rejects_excessive_actions():
    with pytest.raises(ValidationError):
        RemediationProposal(
            summary="Inspect the service",
            actions=[make_action() for _ in range(5)],
            limitations=[],
        )
