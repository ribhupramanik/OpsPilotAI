from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
)
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.remediation.planner import (
    RemediationAbstention,
    RemediationPlanningError,
)
from app.remediation.repository import (
    RemediationInputs,
    RemediationRepository,
)
from app.remediation.schemas import RemediationPlan


def make_investigation():
    incident_id = uuid4()
    observed_at = datetime(2026, 12, 2, 14, 36, tzinfo=UTC)

    context = IncidentContext(
        incident_id=incident_id,
        service_name="demo-api",
        incident_kind="elevated_error_rate",
        severity="critical",
        title="Elevated HTTP error rate",
        first_observed_at=observed_at,
        last_observed_at=observed_at,
    )

    report = InvestigationReport(
        status="completed",
        summary="Application requests are failing",
        hypotheses=[
            {
                "statement": "Elevated HTTP errors were observed",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        recommended_actions=["Inspect the current operational metrics"],
        limitations=["Root cause remains unconfirmed"],
    )

    evidence = EvidenceRecord(
        evidence_id="E1",
        source="prometheus",
        observed_at=observed_at,
        summary="error_rate_percent=100%",
    )

    return Investigation(
        id=uuid4(),
        incident_id=incident_id,
        model_name="openai/gpt-oss-20b",
        incident_context=context.model_dump(mode="json"),
        status="completed",
        report=report.model_dump(mode="json"),
        evidence=[evidence.model_dump(mode="json")],
        tool_calls_used=1,
    )


def make_plan(*actions):
    return RemediationPlan(
        summary="Investigate and recover the sandbox service",
        actions=[
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Investigate the observed HTTP failures",
                "evidence_ids": ["E1"],
            }
            for action in (actions or ("inspect_service_metrics",))
        ],
        limitations=["Current operational conditions require verification"],
    )


def make_repository():
    investigation = make_investigation()

    session = Mock(spec=Session)
    session.get.return_value = investigation

    repository = RemediationRepository(session)

    return repository, session, investigation


def save_result(repository, investigation, result):
    return repository.save_result(
        investigation_id=investigation.id,
        model_name="openai/gpt-oss-120b",
        result=result,
    )


def save_failure(repository, investigation, code="provider_error"):
    return repository.save_failure(
        investigation_id=investigation.id,
        model_name="openai/gpt-oss-120b",
        error=RemediationPlanningError(code=code),
    )


def get_added_attempt(session):
    session.add.assert_called_once()

    attempt = session.add.call_args.args[0]

    assert isinstance(attempt, RemediationAttempt)

    session.commit.assert_not_called()
    session.rollback.assert_not_called()

    return attempt


def test_repository_loads_validated_investigation_inputs():
    repository, session, investigation = make_repository()

    inputs = repository.load_inputs(investigation.id)

    assert isinstance(inputs, RemediationInputs)
    assert isinstance(inputs.context, IncidentContext)
    assert isinstance(inputs.report, InvestigationReport)
    assert isinstance(inputs.evidence, tuple)
    assert isinstance(inputs.evidence[0], EvidenceRecord)

    assert inputs.context.incident_id == investigation.incident_id
    assert inputs.report.status == "completed"
    assert inputs.evidence[0].evidence_id == "E1"

    session.get.assert_called_once_with(
        Investigation,
        investigation.id,
    )

    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_repository_rejects_missing_investigation():
    repository, session, investigation = make_repository()

    session.get.return_value = None

    with pytest.raises(LookupError, match="Investigation not found"):
        repository.load_inputs(investigation.id)


def test_repository_rejects_failed_investigation():
    repository, session, investigation = make_repository()

    investigation.status = "failed"
    investigation.report = None
    investigation.evidence = []

    with pytest.raises(ValueError):
        repository.load_inputs(investigation.id)


def test_repository_rejects_inconsistent_investigation_status():
    repository, session, investigation = make_repository()

    investigation.status = "insufficient_evidence"

    with pytest.raises(ValueError):
        repository.load_inputs(investigation.id)


def test_repository_rejects_mismatched_incident_context():
    repository, session, investigation = make_repository()

    investigation.incident_context["incident_id"] = str(uuid4())

    with pytest.raises(ValueError):
        repository.load_inputs(investigation.id)


def test_repository_rejects_unknown_report_evidence():
    repository, session, investigation = make_repository()

    investigation.report["hypotheses"][0]["evidence_ids"] = ["E999"]

    with pytest.raises(ValueError):
        repository.load_inputs(investigation.id)


def test_repository_rejects_malformed_investigation_report():
    repository, session, investigation = make_repository()

    investigation.report = {}

    with pytest.raises(ValueError):
        repository.load_inputs(investigation.id)


@pytest.mark.parametrize(
    (
        "actions",
        "risk_level",
        "changes_state",
        "requires_approval",
    ),
    [
        (
            ("inspect_service_metrics",),
            "low",
            False,
            False,
        ),
        (
            (
                "check_service_health",
                "inspect_service_metrics",
                "reset_demo_fault",
            ),
            "medium",
            True,
            True,
        ),
    ],
)
def test_repository_persists_plan_with_policy_metadata(
    actions,
    risk_level,
    changes_state,
    requires_approval,
):
    repository, session, investigation = make_repository()

    plan = make_plan(*actions)

    attempt_id = save_result(
        repository,
        investigation,
        plan,
    )

    attempt = get_added_attempt(session)

    assert isinstance(attempt_id, UUID)
    assert attempt.id == attempt_id
    assert attempt.investigation_id == investigation.id
    assert attempt.model_name == "openai/gpt-oss-120b"
    assert attempt.status == "planned"
    assert attempt.plan == plan.model_dump(mode="json")
    assert attempt.abstention is None
    assert attempt.error_code is None
    assert attempt.risk_level == risk_level
    assert attempt.changes_state is changes_state
    assert attempt.requires_approval is requires_approval


def test_repository_persists_abstention():
    repository, session, investigation = make_repository()

    result = RemediationAbstention(
        summary="No suitable operational action",
        limitations=("Insufficient actionable evidence",),
    )

    attempt_id = save_result(
        repository,
        investigation,
        result,
    )

    attempt = get_added_attempt(session)

    assert isinstance(attempt_id, UUID)
    assert attempt.id == attempt_id
    assert attempt.investigation_id == investigation.id
    assert attempt.model_name == "openai/gpt-oss-120b"
    assert attempt.status == "abstained"
    assert attempt.plan is None

    assert attempt.abstention == {
        "summary": "No suitable operational action",
        "limitations": ["Insufficient actionable evidence"],
    }

    assert attempt.risk_level is None
    assert attempt.changes_state is None
    assert attempt.requires_approval is None
    assert attempt.error_code is None


def test_repository_persists_sanitized_planning_failure():
    repository, session, investigation = make_repository()

    attempt_id = save_failure(
        repository,
        investigation,
    )

    attempt = get_added_attempt(session)

    assert isinstance(attempt_id, UUID)
    assert attempt.id == attempt_id
    assert attempt.investigation_id == investigation.id
    assert attempt.model_name == "openai/gpt-oss-120b"
    assert attempt.status == "failed"
    assert attempt.error_code == "provider_error"
    assert attempt.plan is None
    assert attempt.abstention is None
    assert attempt.risk_level is None
    assert attempt.changes_state is None
    assert attempt.requires_approval is None


def test_repository_rejects_unknown_action_evidence():
    repository, session, investigation = make_repository()

    plan = make_plan()
    plan.actions[0].evidence_ids = ["E999"]

    with pytest.raises(ValueError):
        save_result(repository, investigation, plan)

    session.add.assert_not_called()


def test_repository_rejects_mutated_plan():
    repository, session, investigation = make_repository()

    plan = make_plan()
    plan.actions.clear()

    with pytest.raises(ValueError):
        save_result(repository, investigation, plan)

    session.add.assert_not_called()


def test_repository_rejects_policy_violating_plan():
    repository, session, investigation = make_repository()

    plan = make_plan("reset_demo_fault")

    with pytest.raises(ValueError):
        save_result(repository, investigation, plan)

    session.add.assert_not_called()


def test_repository_rejects_invalid_abstention():
    repository, session, investigation = make_repository()

    result = RemediationAbstention(
        summary="No suitable action",
        limitations=(),
    )

    with pytest.raises(ValueError):
        save_result(repository, investigation, result)

    session.add.assert_not_called()


def test_repository_rejects_unexpected_result_type():
    repository, session, investigation = make_repository()

    with pytest.raises(ValueError):
        save_result(
            repository,
            investigation,
            {"approved": True},
        )

    session.add.assert_not_called()


def test_repository_rejects_plan_for_insufficient_evidence():
    repository, session, investigation = make_repository()

    investigation.status = "insufficient_evidence"

    investigation.report = InvestigationReport(
        status="insufficient_evidence",
        summary="No reliable operational evidence",
        hypotheses=[],
        recommended_actions=[],
        limitations=["Evidence unavailable"],
    ).model_dump(mode="json")

    investigation.evidence = []

    with pytest.raises(ValueError):
        save_result(
            repository,
            investigation,
            make_plan(),
        )

    session.add.assert_not_called()


def test_repository_rejects_unrecognized_failure_code():
    repository, session, investigation = make_repository()

    with pytest.raises(ValueError):
        save_failure(
            repository,
            investigation,
            code="unexpected_provider_details",
        )

    session.add.assert_not_called()


def test_repository_rejects_failure_for_missing_investigation():
    repository, session, investigation = make_repository()

    session.get.return_value = None

    with pytest.raises(LookupError):
        save_failure(repository, investigation)

    session.add.assert_not_called()


def test_repository_loads_insufficient_evidence_investigation():
    repository, session, investigation = make_repository()

    investigation.status = "insufficient_evidence"

    investigation.report = InvestigationReport(
        status="insufficient_evidence",
        summary="No reliable evidence available",
        hypotheses=[],
        recommended_actions=[],
        limitations=["Operational evidence unavailable"],
    ).model_dump(mode="json")

    investigation.evidence = []

    inputs = repository.load_inputs(investigation.id)

    assert inputs.report.status == "insufficient_evidence"
    assert inputs.evidence == ()

    session.add.assert_not_called()


def test_repository_rejects_result_for_unsupported_service():
    repository, session, investigation = make_repository()

    investigation.incident_context["service_name"] = "production-api"

    with pytest.raises(
        ValueError,
        match="Unsupported remediation service",
    ):
        save_result(
            repository,
            investigation,
            make_plan(),
        )

    session.add.assert_not_called()
