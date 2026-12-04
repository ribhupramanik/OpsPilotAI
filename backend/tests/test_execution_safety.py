from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models import (
    Incident,
    Investigation,
    RemediationApproval,
    RemediationAttempt,
)
from app.remediation.execution_safety import (
    ExecutionSafetyError,
    validate_execution_eligibility,
)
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
