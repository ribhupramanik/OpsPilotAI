from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.agents.schemas import IncidentContext
from app.models import (
    Incident,
    Investigation,
    RemediationApproval,
    RemediationAttempt,
)
from app.remediation.execution_safety import (
    ExecutionSafetyError,
    validate_execution_eligibility,
    validate_fault_authorization,
)
from app.remediation.fault_client import FaultState
from app.remediation.integrity import compute_review_fingerprint
from app.remediation.schemas import RemediationPlan

OBSERVED_AT = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)


@pytest.fixture
def execution_inputs():
    incident = Incident(
        id=uuid4(),
        title="Sandbox dependency failure",
        description="Order requests are failing",
        service_name="demo-api",
        severity="critical",
        status="open",
        incident_kind="elevated_error_rate",
        first_observed_at=OBSERVED_AT,
        last_observed_at=OBSERVED_AT,
    )

    investigation = Investigation(
        id=uuid4(),
        incident_id=incident.id,
        model_name="openai/gpt-oss-20b",
        status="completed",
        incident_context={
            "incident_id": str(incident.id),
            "service_name": "demo-api",
            "incident_kind": "elevated_error_rate",
            "severity": "critical",
            "title": incident.title,
            "first_observed_at": OBSERVED_AT.isoformat(),
            "last_observed_at": OBSERVED_AT.isoformat(),
        },
        report={
            "status": "completed",
            "summary": "Elevated workload errors detected",
            "hypotheses": [
                {
                    "statement": "Dependency failure is possible",
                    "confidence": "high",
                    "evidence_ids": ["E1"],
                },
            ],
            "recommended_actions": [
                "Inspect current operational conditions",
            ],
            "limitations": [
                "Recovery requires current evidence",
            ],
        },
        evidence=[
            {
                "evidence_id": "E1",
                "source": "prometheus",
                "observed_at": OBSERVED_AT.isoformat(),
                "summary": "error_rate_percent=100%",
            },
        ],
        tool_calls_used=1,
        error_code=None,
        error_stage=None,
        created_at=OBSERVED_AT + timedelta(seconds=5),
    )

    plan = {
        "summary": "Inspect and recover the sandbox",
        "actions": [
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Investigate the observed failure",
                "evidence_ids": ["E1"],
            }
            for action in (
                "check_service_health",
                "inspect_service_metrics",
                "reset_demo_fault",
            )
        ],
        "limitations": [
            "Reset requires independent safety verification",
        ],
    }

    attempt = RemediationAttempt(
        id=uuid4(),
        investigation_id=investigation.id,
        model_name="openai/gpt-oss-20b",
        status="planned",
        plan=plan,
        abstention=None,
        risk_level="medium",
        changes_state=True,
        requires_approval=True,
        error_code=None,
        created_at=OBSERVED_AT + timedelta(seconds=10),
    )

    fingerprint = compute_review_fingerprint(
        attempt=attempt,
        investigation=investigation,
    )

    approval = RemediationApproval(
        id=uuid4(),
        remediation_attempt_id=attempt.id,
        reviewer_id="sandbox-operator",
        decision="approved",
        reason="Approved for controlled sandbox recovery",
        review_fingerprint=fingerprint,
        fingerprint_version=1,
        decided_at=OBSERVED_AT + timedelta(seconds=15),
    )

    return {
        "incident": incident,
        "investigation": investigation,
        "attempt": attempt,
        "approval": approval,
        "review_fingerprint": fingerprint,
    }


def refresh_fingerprint(inputs):
    fingerprint = compute_review_fingerprint(
        attempt=inputs["attempt"],
        investigation=inputs["investigation"],
    )

    inputs["review_fingerprint"] = fingerprint

    if inputs["approval"] is not None:
        inputs["approval"].review_fingerprint = fingerprint


def make_read_only(inputs):
    attempt = inputs["attempt"]

    attempt.plan = {
        **attempt.plan,
        "actions": attempt.plan["actions"][:-1],
    }

    attempt.risk_level = "low"
    attempt.changes_state = False
    attempt.requires_approval = False

    inputs["approval"] = None

    refresh_fingerprint(inputs)


def test_execution_safety_accepts_approved_plan(
    execution_inputs,
):
    plan = validate_execution_eligibility(**execution_inputs)

    assert isinstance(plan, RemediationPlan)

    assert plan.model_dump(mode="json") == (execution_inputs["attempt"].plan)


def test_execution_safety_accepts_read_only_plan(
    execution_inputs,
):
    make_read_only(execution_inputs)

    plan = validate_execution_eligibility(**execution_inputs)

    assert isinstance(plan, RemediationPlan)

    assert [action.action for action in plan.actions] == [
        "check_service_health",
        "inspect_service_metrics",
    ]


def test_execution_safety_accepts_investigating_incident(
    execution_inputs,
):
    execution_inputs["incident"].status = "investigating"

    plan = validate_execution_eligibility(**execution_inputs)

    assert isinstance(plan, RemediationPlan)


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        (
            "failed_attempt",
            "attempt_not_eligible",
        ),
        (
            "abstained_attempt",
            "attempt_not_eligible",
        ),
        (
            "missing_plan",
            "attempt_not_eligible",
        ),
        (
            "wrong_investigation",
            "investigation_mismatch",
        ),
        (
            "wrong_incident",
            "incident_mismatch",
        ),
        (
            "resolved_incident",
            "incident_not_active",
        ),
        (
            "unsupported_service",
            "unsupported_service",
        ),
        (
            "changed_incident_kind",
            "incident_context_mismatch",
        ),
        (
            "changed_incident_start",
            "incident_context_mismatch",
        ),
        (
            "stale_incident_observation",
            "incident_context_mismatch",
        ),
        (
            "stale_request_fingerprint",
            "review_fingerprint_mismatch",
        ),
        (
            "modified_plan",
            "review_fingerprint_mismatch",
        ),
        (
            "modified_report",
            "review_fingerprint_mismatch",
        ),
        (
            "modified_evidence",
            "review_fingerprint_mismatch",
        ),
    ],
)
def test_execution_safety_rejects_invalid_context(
    execution_inputs,
    scenario,
    error_code,
):
    attempt = execution_inputs["attempt"]
    investigation = execution_inputs["investigation"]
    incident = execution_inputs["incident"]

    if scenario == "failed_attempt":
        attempt.status = "failed"

    elif scenario == "abstained_attempt":
        attempt.status = "abstained"

    elif scenario == "missing_plan":
        attempt.plan = None

    elif scenario == "wrong_investigation":
        attempt.investigation_id = uuid4()

    elif scenario == "wrong_incident":
        investigation.incident_id = uuid4()

    elif scenario == "resolved_incident":
        incident.status = "resolved"

    elif scenario == "unsupported_service":
        incident.service_name = "production-api"

    elif scenario == "changed_incident_kind":
        incident.incident_kind = "high_latency"

    elif scenario == "changed_incident_start":
        incident.first_observed_at = OBSERVED_AT - timedelta(minutes=1)

    elif scenario == "stale_incident_observation":
        incident.last_observed_at = OBSERVED_AT - timedelta(seconds=1)

    elif scenario == "stale_request_fingerprint":
        execution_inputs["review_fingerprint"] = "b" * 64

    elif scenario == "modified_plan":
        attempt.plan["summary"] = "Modified recovery proposal"

    elif scenario == "modified_report":
        investigation.report["summary"] = "Modified investigation"

    else:
        investigation.evidence[0]["summary"] = "error_rate_percent=0%"

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == error_code


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        (
            "missing_approval",
            "approval_required",
        ),
        (
            "rejected_approval",
            "approval_not_granted",
        ),
        (
            "wrong_attempt",
            "approval_attempt_mismatch",
        ),
        (
            "wrong_fingerprint",
            "approval_fingerprint_mismatch",
        ),
        (
            "wrong_version",
            "approval_fingerprint_mismatch",
        ),
        (
            "unexpected_approval",
            "unexpected_approval",
        ),
    ],
)
def test_execution_safety_rejects_invalid_approval(
    execution_inputs,
    scenario,
    error_code,
):
    approval = execution_inputs["approval"]

    if scenario == "missing_approval":
        execution_inputs["approval"] = None

    elif scenario == "rejected_approval":
        approval.decision = "rejected"

    elif scenario == "wrong_attempt":
        approval.remediation_attempt_id = uuid4()

    elif scenario == "wrong_fingerprint":
        approval.review_fingerprint = "b" * 64

    elif scenario == "wrong_version":
        approval.fingerprint_version = 2

    else:
        make_read_only(execution_inputs)
        execution_inputs["approval"] = approval

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == error_code


@pytest.mark.parametrize(
    "scenario",
    [
        "incorrect_risk",
        "incorrect_state_change",
        "incorrect_approval_requirement",
        "missing_policy_metadata",
    ],
)
def test_execution_safety_recomputes_policy(
    execution_inputs,
    scenario,
):
    attempt = execution_inputs["attempt"]

    if scenario == "incorrect_risk":
        attempt.risk_level = "low"

    elif scenario == "incorrect_state_change":
        attempt.changes_state = False

    elif scenario == "incorrect_approval_requirement":
        attempt.requires_approval = False

    else:
        attempt.requires_approval = None

    refresh_fingerprint(execution_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == "policy_metadata_mismatch"


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        (
            "unknown_action",
            "invalid_plan",
        ),
        (
            "unsafe_action_order",
            "policy_rejected",
        ),
        (
            "missing_reset_diagnostics",
            "policy_rejected",
        ),
        (
            "unknown_plan_evidence",
            "invalid_evidence",
        ),
        (
            "unknown_report_evidence",
            "invalid_evidence",
        ),
        (
            "duplicate_evidence",
            "invalid_evidence",
        ),
        (
            "missing_evidence",
            "invalid_evidence",
        ),
        (
            "failed_investigation",
            "investigation_not_eligible",
        ),
        (
            "wrong_context_incident",
            "incident_context_mismatch",
        ),
        (
            "invalid_context",
            "invalid_investigation",
        ),
        (
            "invalid_report",
            "invalid_investigation",
        ),
    ],
)
def test_execution_safety_revalidates_reviewed_data(
    execution_inputs,
    scenario,
    error_code,
):
    attempt = execution_inputs["attempt"]
    investigation = execution_inputs["investigation"]

    if scenario == "unknown_action":
        attempt.plan["actions"][0]["action"] = "execute_shell_command"

    elif scenario == "unsafe_action_order":
        actions = attempt.plan["actions"]

        attempt.plan["actions"] = [
            actions[2],
            actions[0],
            actions[1],
        ]

    elif scenario == "missing_reset_diagnostics":
        attempt.plan["actions"] = [attempt.plan["actions"][-1]]

    elif scenario == "unknown_plan_evidence":
        attempt.plan["actions"][0]["evidence_ids"] = ["E999"]

    elif scenario == "unknown_report_evidence":
        investigation.report["hypotheses"][0]["evidence_ids"] = ["E999"]

    elif scenario == "duplicate_evidence":
        investigation.evidence.append(dict(investigation.evidence[0]))

    elif scenario == "missing_evidence":
        investigation.evidence = []

    elif scenario == "failed_investigation":
        investigation.status = "failed"

    elif scenario == "wrong_context_incident":
        investigation.incident_context["incident_id"] = str(uuid4())

    elif scenario == "invalid_context":
        investigation.incident_context = {}

    else:
        investigation.report = {}

    refresh_fingerprint(execution_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == error_code


def test_execution_safety_accepts_newer_incident_observation(
    execution_inputs,
):
    execution_inputs["incident"].last_observed_at = OBSERVED_AT + timedelta(seconds=30)

    plan = validate_execution_eligibility(**execution_inputs)

    assert isinstance(plan, RemediationPlan)


def test_execution_safety_rejects_nonfinite_review_data(
    execution_inputs,
):
    execution_inputs["attempt"].plan["summary"] = float("nan")

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == "invalid_review_data"


@pytest.mark.parametrize(
    "last_observed_at",
    [
        None,
        datetime(2026, 12, 4, 6, 0),
    ],
)
def test_execution_safety_rejects_invalid_incident_timestamp(
    execution_inputs,
    last_observed_at,
):
    execution_inputs["incident"].last_observed_at = last_observed_at

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == "incident_context_mismatch"


def test_execution_safety_rejects_context_service_mismatch(
    execution_inputs,
):
    execution_inputs["investigation"].incident_context["service_name"] = "another-api"

    refresh_fingerprint(execution_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == "incident_context_mismatch"


def test_execution_safety_rejects_inconsistent_report_status(
    execution_inputs,
):
    report = execution_inputs["investigation"].report

    report["status"] = "insufficient_evidence"
    report["hypotheses"] = []

    refresh_fingerprint(execution_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == "investigation_not_eligible"


def test_execution_safety_rejects_invalid_evidence_record(
    execution_inputs,
):
    execution_inputs["investigation"].evidence[0]["source"] = "untrusted-source"

    refresh_fingerprint(execution_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_execution_eligibility(**execution_inputs)

    assert captured.value.code == "invalid_evidence"


AUTHORIZATION_TIME = OBSERVED_AT + timedelta(seconds=60)


@pytest.fixture
def fault_authorization_inputs(execution_inputs):
    fault = FaultState.model_validate(
        {
            "instance_id": str(uuid4()),
            "generation": 7,
            "mode": "dependency_failure",
            "changed_at": (OBSERVED_AT - timedelta(minutes=2)).isoformat(),
        }
    )

    execution_inputs["investigation"].incident_context["fault_state"] = (
        fault.model_dump(mode="json")
    )

    refresh_fingerprint(execution_inputs)

    return {
        **execution_inputs,
        "current_fault": fault,
        "evaluation_time": AUTHORIZATION_TIME,
    }


def test_fault_authorization_accepts_matching_episode(
    fault_authorization_inputs,
):
    authorized_fault = validate_fault_authorization(**fault_authorization_inputs)

    assert isinstance(authorized_fault, FaultState)

    assert authorized_fault == (fault_authorization_inputs["current_fault"])


def test_fault_authorization_rejects_legacy_approval(
    execution_inputs,
    fault_authorization_inputs,
):
    execution_inputs["investigation"].incident_context.pop("fault_state")

    refresh_fingerprint(execution_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(
            **execution_inputs,
            current_fault=(fault_authorization_inputs["current_fault"]),
            evaluation_time=AUTHORIZATION_TIME,
        )

    assert captured.value.code == "fault_binding_required"


def test_fault_authorization_rejects_modified_reviewed_fault(
    fault_authorization_inputs,
):
    investigation = fault_authorization_inputs["investigation"]

    investigation.incident_context["fault_state"]["generation"] = 8

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "review_fingerprint_mismatch"


@pytest.mark.parametrize(
    "scenario",
    [
        "different_instance",
        "new_generation",
        "different_mode",
        "different_timestamp",
    ],
)
def test_fault_authorization_rejects_changed_episode(
    fault_authorization_inputs,
    scenario,
):
    current_fault = fault_authorization_inputs["current_fault"]

    if scenario == "different_instance":
        overrides = {
            "instance_id": uuid4(),
        }

    elif scenario == "new_generation":
        overrides = {
            "generation": current_fault.generation + 1,
        }

    elif scenario == "different_mode":
        overrides = {
            "mode": "error_rate",
        }

    else:
        overrides = {
            "changed_at": (current_fault.changed_at + timedelta(seconds=1)),
        }

    fault_authorization_inputs["current_fault"] = current_fault.model_copy(
        update=overrides
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "fault_episode_mismatch"


def test_fault_authorization_rejects_normal_service(
    fault_authorization_inputs,
):
    current_fault = fault_authorization_inputs["current_fault"]

    normal_fault = current_fault.model_copy(
        update={"mode": "normal"},
    )

    fault_authorization_inputs["current_fault"] = normal_fault

    fault_authorization_inputs["investigation"].incident_context["fault_state"] = (
        normal_fault.model_dump(mode="json")
    )

    refresh_fingerprint(fault_authorization_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "fault_not_active"


def test_fault_authorization_rejects_fault_newer_than_incident(
    fault_authorization_inputs,
):
    current_fault = fault_authorization_inputs["current_fault"]

    newer_fault = current_fault.model_copy(
        update={
            "changed_at": (OBSERVED_AT + timedelta(seconds=1)),
        },
    )

    fault_authorization_inputs["current_fault"] = newer_fault

    fault_authorization_inputs["investigation"].incident_context["fault_state"] = (
        newer_fault.model_dump(mode="json")
    )

    refresh_fingerprint(fault_authorization_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "fault_newer_than_incident"


def test_fault_authorization_rejects_invalid_current_snapshot(
    fault_authorization_inputs,
):
    current_fault = fault_authorization_inputs["current_fault"]

    fault_authorization_inputs["current_fault"] = current_fault.model_copy(
        update={"generation": True},
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "invalid_fault_state"


def test_fault_authorization_rejects_invalid_reviewed_snapshot(
    fault_authorization_inputs,
):
    fault_authorization_inputs["investigation"].incident_context["fault_state"][
        "generation"
    ] = -1

    refresh_fingerprint(fault_authorization_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "invalid_investigation"


@pytest.mark.parametrize(
    "incident_kind",
    [
        "high_latency",
        "target_unavailable",
    ],
)
def test_fault_authorization_rejects_incompatible_incident(
    fault_authorization_inputs,
    incident_kind,
):
    fault_authorization_inputs["incident"].incident_kind = incident_kind

    fault_authorization_inputs["investigation"].incident_context["incident_kind"] = (
        incident_kind
    )

    refresh_fingerprint(fault_authorization_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "fault_incident_mismatch"


@pytest.mark.parametrize(
    ("mode", "incident_kind"),
    [
        ("error_rate", "elevated_error_rate"),
        ("dependency_failure", "elevated_error_rate"),
        ("high_latency", "high_latency"),
    ],
)
def test_fault_authorization_accepts_compatible_incident(
    fault_authorization_inputs,
    mode,
    incident_kind,
):
    current_fault = fault_authorization_inputs["current_fault"].model_copy(
        update={"mode": mode},
    )

    fault_authorization_inputs["current_fault"] = current_fault

    fault_authorization_inputs["incident"].incident_kind = incident_kind

    context = fault_authorization_inputs["investigation"].incident_context

    context["incident_kind"] = incident_kind

    context["fault_state"] = current_fault.model_dump(
        mode="json",
    )

    refresh_fingerprint(fault_authorization_inputs)

    result = validate_fault_authorization(**fault_authorization_inputs)

    assert result == current_fault


def test_fault_authorization_rejects_read_only_plan(
    fault_authorization_inputs,
):
    make_read_only(fault_authorization_inputs)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "state_change_not_authorized"


def test_fault_authorization_rejects_expired_approval(
    fault_authorization_inputs,
):
    approval = fault_authorization_inputs["approval"]

    fault_authorization_inputs["evaluation_time"] = approval.decided_at + timedelta(
        minutes=10, seconds=1
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "approval_expired"


def test_fault_authorization_rejects_stale_investigation(
    fault_authorization_inputs,
):
    evaluation_time = OBSERVED_AT + timedelta(minutes=16)

    fault_authorization_inputs["evaluation_time"] = evaluation_time

    fault_authorization_inputs["approval"].decided_at = evaluation_time - timedelta(
        seconds=30
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "investigation_expired"


@pytest.mark.parametrize(
    "scenario",
    [
        "future_approval",
        "approval_before_plan",
        "plan_before_investigation",
        "investigation_before_observation",
        "missing_approval_timestamp",
        "naive_approval_timestamp",
        "missing_plan_timestamp",
        "future_incident_observation",
        "naive_evaluation_timestamp",
    ],
)
def test_fault_authorization_rejects_invalid_chronology(
    fault_authorization_inputs,
    scenario,
):
    approval = fault_authorization_inputs["approval"]
    attempt = fault_authorization_inputs["attempt"]
    investigation = fault_authorization_inputs["investigation"]

    if scenario == "future_approval":
        approval.decided_at = AUTHORIZATION_TIME + timedelta(seconds=1)

    elif scenario == "approval_before_plan":
        approval.decided_at = attempt.created_at - timedelta(seconds=1)

    elif scenario == "plan_before_investigation":
        attempt.created_at = investigation.created_at - timedelta(seconds=1)

    elif scenario == "investigation_before_observation":
        investigation.created_at = OBSERVED_AT - timedelta(seconds=1)

    elif scenario == "missing_approval_timestamp":
        approval.decided_at = None

    elif scenario == "naive_approval_timestamp":
        approval.decided_at = approval.decided_at.replace(
            tzinfo=None,
        )

    elif scenario == "missing_plan_timestamp":
        attempt.created_at = None

    elif scenario == "future_incident_observation":
        fault_authorization_inputs["incident"].last_observed_at = (
            AUTHORIZATION_TIME + timedelta(seconds=1)
        )

    else:
        fault_authorization_inputs["evaluation_time"] = AUTHORIZATION_TIME.replace(
            tzinfo=None
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == ("invalid_authorization_timestamps")


def test_fault_authorization_accepts_approval_at_expiry_boundary(
    fault_authorization_inputs,
):
    approval = fault_authorization_inputs["approval"]

    fault_authorization_inputs["evaluation_time"] = approval.decided_at + timedelta(
        minutes=10
    )

    result = validate_fault_authorization(**fault_authorization_inputs)

    assert result == fault_authorization_inputs["current_fault"]


def test_legacy_context_serialization_excludes_fault_binding(
    execution_inputs,
):
    context = IncidentContext.model_validate(
        execution_inputs["investigation"].incident_context,
    )

    assert context.fault_state is None

    assert "fault_state" not in context.model_dump()

    assert "fault_state" not in context.model_dump(
        mode="json",
    )


def test_bound_context_serialization_preserves_fault_identity(
    fault_authorization_inputs,
):
    context = IncidentContext.model_validate(
        fault_authorization_inputs["investigation"].incident_context,
    )

    current_fault = fault_authorization_inputs["current_fault"]

    assert context.fault_state == current_fault

    assert context.model_dump(
        mode="json",
    )["fault_state"] == current_fault.model_dump(
        mode="json",
    )


def test_newer_monitoring_observation_does_not_refresh_authorization(
    fault_authorization_inputs,
):
    evaluation_time = OBSERVED_AT + timedelta(minutes=16)

    fault_authorization_inputs["evaluation_time"] = evaluation_time

    fault_authorization_inputs["incident"].last_observed_at = (
        evaluation_time - timedelta(seconds=5)
    )

    fault_authorization_inputs["approval"].decided_at = evaluation_time - timedelta(
        seconds=30
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_fault_authorization(**fault_authorization_inputs)

    assert captured.value.code == "investigation_expired"


def test_fault_authorization_accepts_investigation_expiry_boundary(
    fault_authorization_inputs,
):
    evaluation_time = OBSERVED_AT + timedelta(minutes=15)

    fault_authorization_inputs["evaluation_time"] = evaluation_time

    fault_authorization_inputs["approval"].decided_at = evaluation_time - timedelta(
        seconds=30
    )

    result = validate_fault_authorization(**fault_authorization_inputs)

    assert result == fault_authorization_inputs["current_fault"]
