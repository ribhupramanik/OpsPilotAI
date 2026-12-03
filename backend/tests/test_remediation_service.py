from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
)
from app.remediation.planner import (
    RemediationAbstention,
    RemediationPlanner,
    RemediationPlanningError,
)
from app.remediation.repository import (
    RemediationInputs,
    RemediationRepository,
)
from app.remediation.schemas import RemediationPlan
from app.remediation.service import RemediationService


@pytest.fixture
def workflow(monkeypatch):
    observed_at = datetime(2026, 12, 2, 14, 36, tzinfo=UTC)

    investigation_id = uuid4()
    attempt_id = uuid4()
    model_name = "openai/gpt-oss-20b"

    context = IncidentContext(
        incident_id=uuid4(),
        service_name="demo-api",
        incident_kind="elevated_error_rate",
        severity="critical",
        title="Elevated HTTP error rate",
        first_observed_at=observed_at,
        last_observed_at=observed_at,
    )

    report = InvestigationReport(
        status="completed",
        summary="Elevated HTTP error rate observed",
        hypotheses=[
            {
                "statement": "Application requests are failing",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        recommended_actions=[
            "Inspect current operational metrics",
        ],
        limitations=[
            "Root cause remains unconfirmed",
        ],
    )

    evidence = EvidenceRecord(
        evidence_id="E1",
        source="prometheus",
        observed_at=observed_at,
        summary="error_rate_percent=100%",
    )

    inputs = RemediationInputs(
        context=context,
        report=report,
        evidence=(evidence,),
    )

    plan = RemediationPlan(
        summary="Inspect current operational metrics",
        actions=[
            {
                "action": "inspect_service_metrics",
                "target_service": "demo-api",
                "reason": "Determine whether errors persist",
                "evidence_ids": ["E1"],
            }
        ],
        limitations=[
            "Historical evidence requires verification",
        ],
    )

    read_session = Mock(spec=Session)
    write_session = Mock(spec=Session)

    session_factory = Mock(side_effect=[read_session, write_session])

    reader = Mock(spec=RemediationRepository)
    writer = Mock(spec=RemediationRepository)

    reader.load_inputs.return_value = inputs

    writer.save_result.return_value = attempt_id
    writer.save_failure.return_value = attempt_id

    repository_factory = Mock(side_effect=[reader, writer])

    monkeypatch.setattr(
        "app.remediation.service.RemediationRepository",
        repository_factory,
    )

    planner = Mock(spec=RemediationPlanner)
    planner.propose.return_value = plan

    service = RemediationService(
        planner=planner,
        session_factory=session_factory,
        model_name=model_name,
    )

    return SimpleNamespace(
        service=service,
        planner=planner,
        reader=reader,
        writer=writer,
        read_session=read_session,
        write_session=write_session,
        session_factory=session_factory,
        repository_factory=repository_factory,
        investigation_id=investigation_id,
        attempt_id=attempt_id,
        model_name=model_name,
        inputs=inputs,
        plan=plan,
    )


def test_service_generates_and_persists_remediation_plan(workflow):
    result = workflow.service.run(workflow.investigation_id)

    assert result == workflow.attempt_id

    workflow.reader.load_inputs.assert_called_once_with(workflow.investigation_id)

    workflow.planner.propose.assert_called_once_with(
        context=workflow.inputs.context,
        report=workflow.inputs.report,
        evidence=workflow.inputs.evidence,
    )

    workflow.writer.save_result.assert_called_once_with(
        investigation_id=workflow.investigation_id,
        model_name=workflow.model_name,
        result=workflow.plan,
    )

    workflow.writer.save_failure.assert_not_called()

    assert workflow.repository_factory.call_args_list == [
        call(workflow.read_session),
        call(workflow.write_session),
    ]

    assert workflow.session_factory.call_count == 2

    workflow.read_session.commit.assert_not_called()
    workflow.read_session.close.assert_called_once()

    workflow.write_session.commit.assert_called_once()
    workflow.write_session.close.assert_called_once()
    workflow.write_session.rollback.assert_not_called()


def test_service_closes_read_session_before_inference(workflow):
    def propose(**kwargs):
        workflow.read_session.close.assert_called_once()

        assert workflow.session_factory.call_count == 1

        workflow.writer.save_result.assert_not_called()
        workflow.writer.save_failure.assert_not_called()

        return workflow.plan

    workflow.planner.propose.side_effect = propose

    result = workflow.service.run(workflow.investigation_id)

    assert result == workflow.attempt_id

    workflow.write_session.commit.assert_called_once()


def test_service_persists_abstention(workflow):
    abstention = RemediationAbstention(
        summary="No suitable remediation action",
        limitations=("Insufficient actionable evidence",),
    )

    workflow.planner.propose.return_value = abstention

    result = workflow.service.run(workflow.investigation_id)

    assert result == workflow.attempt_id

    workflow.writer.save_result.assert_called_once_with(
        investigation_id=workflow.investigation_id,
        model_name=workflow.model_name,
        result=abstention,
    )

    workflow.writer.save_failure.assert_not_called()
    workflow.write_session.commit.assert_called_once()


@pytest.mark.parametrize(
    "code",
    [
        "insufficient_evidence",
        "unsupported_service",
        "provider_error",
        "invalid_plan",
        "invalid_input",
        "policy_rejected",
    ],
)
def test_service_persists_expected_planning_failure(
    workflow,
    code,
):
    error = RemediationPlanningError(code=code)

    workflow.planner.propose.side_effect = error

    result = workflow.service.run(workflow.investigation_id)

    assert result == workflow.attempt_id

    workflow.writer.save_failure.assert_called_once_with(
        investigation_id=workflow.investigation_id,
        model_name=workflow.model_name,
        error=error,
    )

    workflow.writer.save_result.assert_not_called()

    workflow.read_session.close.assert_called_once()
    workflow.write_session.commit.assert_called_once()
    workflow.write_session.close.assert_called_once()


@pytest.mark.parametrize(
    "error",
    [
        LookupError("Investigation not found"),
        ValueError("Invalid investigation data"),
    ],
)
def test_service_does_not_plan_when_loading_fails(
    workflow,
    error,
):
    workflow.reader.load_inputs.side_effect = error

    with pytest.raises(type(error), match=str(error)):
        workflow.service.run(workflow.investigation_id)

    workflow.planner.propose.assert_not_called()

    workflow.writer.save_result.assert_not_called()
    workflow.writer.save_failure.assert_not_called()

    workflow.session_factory.assert_called_once()

    workflow.read_session.rollback.assert_called_once()
    workflow.read_session.close.assert_called_once()
    workflow.read_session.commit.assert_not_called()


def test_service_propagates_unexpected_planner_error(workflow):
    workflow.planner.propose.side_effect = RuntimeError("Unexpected programming error")

    with pytest.raises(
        RuntimeError,
        match="Unexpected programming error",
    ):
        workflow.service.run(workflow.investigation_id)

    workflow.writer.save_result.assert_not_called()
    workflow.writer.save_failure.assert_not_called()

    workflow.session_factory.assert_called_once()
    workflow.read_session.close.assert_called_once()


def test_service_rolls_back_when_result_persistence_fails(
    workflow,
):
    workflow.writer.save_result.side_effect = SQLAlchemyError("Database write failed")

    with pytest.raises(
        SQLAlchemyError,
        match="Database write failed",
    ):
        workflow.service.run(workflow.investigation_id)

    workflow.write_session.rollback.assert_called_once()
    workflow.write_session.close.assert_called_once()
    workflow.write_session.commit.assert_not_called()

    workflow.writer.save_failure.assert_not_called()


def test_service_rolls_back_when_failure_persistence_fails(
    workflow,
):
    workflow.planner.propose.side_effect = RemediationPlanningError(
        code="provider_error"
    )

    workflow.writer.save_failure.side_effect = SQLAlchemyError("Database write failed")

    with pytest.raises(
        SQLAlchemyError,
        match="Database write failed",
    ):
        workflow.service.run(workflow.investigation_id)

    workflow.write_session.rollback.assert_called_once()
    workflow.write_session.close.assert_called_once()
    workflow.write_session.commit.assert_not_called()

    workflow.writer.save_result.assert_not_called()


@pytest.mark.parametrize(
    "planning_failed",
    [False, True],
)
def test_service_rolls_back_when_commit_fails(
    workflow,
    planning_failed,
):
    if planning_failed:
        workflow.planner.propose.side_effect = RemediationPlanningError(
            code="provider_error"
        )

    workflow.write_session.commit.side_effect = SQLAlchemyError(
        "Database commit failed"
    )

    with pytest.raises(
        SQLAlchemyError,
        match="Database commit failed",
    ):
        workflow.service.run(workflow.investigation_id)

    workflow.write_session.commit.assert_called_once()
    workflow.write_session.rollback.assert_called_once()
    workflow.write_session.close.assert_called_once()
