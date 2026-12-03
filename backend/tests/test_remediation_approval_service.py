from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.models.remediation_approval import RemediationApproval
from app.remediation.approval_schemas import ApprovalRequest
from app.remediation.approval_service import (
    ApprovalConflictError,
    ApprovalService,
)
from app.remediation.integrity import compute_review_fingerprint


@pytest.fixture
def workflow():
    incident_id = uuid4()
    investigation_id = uuid4()
    attempt_id = uuid4()

    observed_at = datetime.now(UTC).isoformat()

    investigation = Investigation(
        id=investigation_id,
        incident_id=incident_id,
        model_name="openai/gpt-oss-20b",
        incident_context={
            "incident_id": str(incident_id),
            "service_name": "demo-api",
            "incident_kind": "elevated_error_rate",
            "severity": "critical",
            "title": "Elevated HTTP error rate",
            "first_observed_at": observed_at,
            "last_observed_at": observed_at,
        },
        status="completed",
        report={
            "status": "completed",
            "summary": "Elevated HTTP error rate observed",
            "hypotheses": [
                {
                    "statement": "Application requests are failing",
                    "confidence": "high",
                    "evidence_ids": ["E1"],
                }
            ],
            "recommended_actions": [
                "Inspect current operational metrics",
            ],
            "limitations": [
                "Root cause remains unconfirmed",
            ],
        },
        evidence=[
            {
                "evidence_id": "E1",
                "source": "prometheus",
                "observed_at": observed_at,
                "summary": "error_rate_percent=100%",
            }
        ],
        tool_calls_used=1,
    )

    attempt = RemediationAttempt(
        id=attempt_id,
        investigation_id=investigation_id,
        model_name="openai/gpt-oss-20b",
        status="planned",
        plan={
            "summary": "Inspect and conditionally recover the sandbox",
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
                "Current service conditions require verification",
            ],
        },
        risk_level="medium",
        changes_state=True,
        requires_approval=True,
    )

    session = Mock(spec=Session)

    def get_record(model, identifier, **kwargs):
        if model is RemediationAttempt:
            return attempt if identifier == attempt.id else None

        if model is Investigation:
            return investigation if identifier == investigation.id else None

        return None

    session.get.side_effect = get_record
    session.scalar.return_value = None

    factory = Mock(return_value=session)

    service = ApprovalService(
        session_factory=factory,
    )

    request = ApprovalRequest(
        decision="approved",
        reason="Reviewed the sandbox recovery proposal",
        review_fingerprint=compute_review_fingerprint(
            attempt=attempt,
            investigation=investigation,
        ),
    )

    return SimpleNamespace(
        service=service,
        session=session,
        factory=factory,
        attempt=attempt,
        investigation=investigation,
        request=request,
        reviewer_id="operator-001",
    )


def decide(workflow, **overrides):
    values = {
        "attempt_id": workflow.attempt.id,
        "request": workflow.request,
        "reviewer_id": workflow.reviewer_id,
    }

    values.update(overrides)

    return workflow.service.decide(**values)


def refresh_fingerprint(workflow):
    workflow.request.review_fingerprint = compute_review_fingerprint(
        attempt=workflow.attempt,
        investigation=workflow.investigation,
    )


def assert_no_decision(workflow):
    workflow.session.add.assert_not_called()
    workflow.session.commit.assert_not_called()
    workflow.session.close.assert_called_once()


@pytest.mark.parametrize(
    "decision",
    ["approved", "rejected"],
)
def test_service_persists_human_decision(
    workflow,
    decision,
):
    workflow.request.decision = decision

    approval_id = decide(workflow)

    assert isinstance(approval_id, UUID)

    workflow.session.add.assert_called_once()

    approval = workflow.session.add.call_args.args[0]

    assert isinstance(approval, RemediationApproval)
    assert approval.id == approval_id

    assert approval.remediation_attempt_id == workflow.attempt.id

    assert approval.reviewer_id == workflow.reviewer_id
    assert approval.decision == decision
    assert approval.reason == workflow.request.reason

    assert approval.review_fingerprint == workflow.request.review_fingerprint

    assert approval.fingerprint_version == 1

    assert workflow.session.get.call_args_list[:2] == [
        call(
            RemediationAttempt,
            workflow.attempt.id,
            with_for_update=True,
        ),
        call(
            Investigation,
            workflow.investigation.id,
            with_for_update=True,
        ),
    ]

    workflow.factory.assert_called_once()
    workflow.session.commit.assert_called_once()
    workflow.session.close.assert_called_once()
    workflow.session.rollback.assert_not_called()

    assert workflow.attempt.status == "planned"
    assert workflow.attempt.requires_approval is True

    assert (
        compute_review_fingerprint(
            attempt=workflow.attempt,
            investigation=workflow.investigation,
        )
        == workflow.request.review_fingerprint
    )


def test_service_rejects_missing_attempt(workflow):
    with pytest.raises(LookupError):
        decide(workflow, attempt_id=uuid4())

    assert_no_decision(workflow)


def test_service_rejects_missing_investigation(workflow):
    workflow.attempt.investigation_id = uuid4()

    with pytest.raises(LookupError):
        decide(workflow)

    assert_no_decision(workflow)


def test_service_rejects_existing_decision(workflow):
    workflow.session.scalar.return_value = RemediationApproval(
        id=uuid4(),
        remediation_attempt_id=workflow.attempt.id,
        decision="rejected",
    )

    with pytest.raises(ApprovalConflictError):
        decide(workflow)

    assert_no_decision(workflow)


@pytest.mark.parametrize(
    "modified_record",
    ["plan", "report", "evidence"],
)
def test_service_rejects_stale_review_fingerprint(
    workflow,
    modified_record,
):
    if modified_record == "plan":
        workflow.attempt.plan["summary"] = "Modified plan"

    elif modified_record == "report":
        workflow.investigation.report["summary"] = "Modified investigation report"

    else:
        workflow.investigation.evidence[0]["summary"] = "error_rate_percent=90%"

    with pytest.raises(ApprovalConflictError):
        decide(workflow)

    assert_no_decision(workflow)
    workflow.session.rollback.assert_called_once()


@pytest.mark.parametrize(
    "reviewer_id",
    [
        None,
        "",
        "   ",
        "a" * 256,
        " operator-001 ",
    ],
)
def test_service_rejects_invalid_reviewer_identity(
    workflow,
    reviewer_id,
):
    with pytest.raises(ValueError):
        decide(workflow, reviewer_id=reviewer_id)

    workflow.factory.assert_not_called()
    workflow.session.add.assert_not_called()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("decision", "pending"),
        ("reason", ""),
        ("review_fingerprint", "invalid"),
    ],
)
def test_service_revalidates_mutated_request(
    workflow,
    field,
    value,
):
    setattr(workflow.request, field, value)

    with pytest.raises(ValueError):
        decide(workflow)

    workflow.factory.assert_not_called()
    workflow.session.add.assert_not_called()


@pytest.mark.parametrize(
    "status",
    ["abstained", "failed"],
)
def test_service_rejects_nonplanned_attempt(
    workflow,
    status,
):
    workflow.attempt.status = status
    workflow.attempt.plan = None

    with pytest.raises(ValueError):
        decide(workflow)

    assert_no_decision(workflow)


def test_service_rejects_read_only_plan(workflow):
    workflow.attempt.plan["actions"] = [workflow.attempt.plan["actions"][0]]

    workflow.attempt.risk_level = "low"
    workflow.attempt.changes_state = False
    workflow.attempt.requires_approval = False

    refresh_fingerprint(workflow)

    with pytest.raises(ValueError):
        decide(workflow)

    assert_no_decision(workflow)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("risk_level", "low"),
        ("changes_state", False),
        ("requires_approval", False),
    ],
)
def test_service_rejects_inconsistent_policy_metadata(
    workflow,
    field,
    value,
):
    setattr(workflow.attempt, field, value)

    refresh_fingerprint(workflow)

    with pytest.raises(ValueError):
        decide(workflow)

    assert_no_decision(workflow)


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_evidence",
        "missing_diagnostics",
        "empty_actions",
    ],
)
def test_service_rejects_invalid_stored_plan(
    workflow,
    mutation,
):
    actions = workflow.attempt.plan["actions"]

    if mutation == "unknown_evidence":
        actions[0]["evidence_ids"] = ["E999"]

    elif mutation == "missing_diagnostics":
        workflow.attempt.plan["actions"] = [actions[-1]]

    else:
        workflow.attempt.plan["actions"] = []

    refresh_fingerprint(workflow)

    with pytest.raises(ValueError):
        decide(workflow)

    assert_no_decision(workflow)


@pytest.mark.parametrize(
    "mutation",
    [
        "inconsistent_status",
        "mismatched_incident",
        "duplicate_evidence",
        "unsupported_service",
    ],
)
def test_service_rejects_invalid_investigation(
    workflow,
    mutation,
):
    investigation = workflow.investigation

    if mutation == "inconsistent_status":
        investigation.status = "insufficient_evidence"

    elif mutation == "mismatched_incident":
        investigation.incident_context["incident_id"] = str(uuid4())

    elif mutation == "duplicate_evidence":
        investigation.evidence.append(dict(investigation.evidence[0]))

    else:
        investigation.incident_context["service_name"] = "production-api"

    refresh_fingerprint(workflow)

    with pytest.raises(ValueError):
        decide(workflow)

    assert_no_decision(workflow)


def test_service_rejects_insufficient_investigation_evidence(
    workflow,
):
    investigation = workflow.investigation

    investigation.status = "insufficient_evidence"

    investigation.report = {
        "status": "insufficient_evidence",
        "summary": "Operational evidence unavailable",
        "hypotheses": [],
        "recommended_actions": [],
        "limitations": ["Insufficient evidence"],
    }

    investigation.evidence = []

    refresh_fingerprint(workflow)

    with pytest.raises(ValueError):
        decide(workflow)

    assert_no_decision(workflow)


def test_service_rolls_back_when_persistence_fails(workflow):
    workflow.session.add.side_effect = SQLAlchemyError("Database write failed")

    with pytest.raises(
        SQLAlchemyError,
        match="Database write failed",
    ):
        decide(workflow)

    workflow.session.rollback.assert_called_once()
    workflow.session.close.assert_called_once()
    workflow.session.commit.assert_not_called()


def test_service_rolls_back_when_commit_fails(workflow):
    workflow.session.commit.side_effect = SQLAlchemyError("Database commit failed")

    with pytest.raises(
        SQLAlchemyError,
        match="Database commit failed",
    ):
        decide(workflow)

    workflow.session.commit.assert_called_once()
    workflow.session.rollback.assert_called_once()
    workflow.session.close.assert_called_once()
