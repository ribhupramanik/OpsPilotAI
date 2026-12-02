from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from app.agents.graph import (
    InvestigationAgent,
    InvestigationExecutionError,
)
from app.agents.repository import InvestigationRepository
from app.agents.schemas import (
    EvidenceRecord,
    Hypothesis,
    IncidentContext,
    InvestigationReport,
)
from app.agents.service import InvestigationService
from app.agents.state import initialize_investigation
from app.models.incident import Incident
from app.models.investigation import Investigation

INCIDENT_ID = UUID("12345678-1234-4321-8765-123456789abc")

MODEL_NAME = "openai/gpt-oss-20b"

OBSERVED_AT = datetime(
    2026,
    12,
    2,
    7,
    0,
    30,
    tzinfo=UTC,
)


@pytest.fixture
def incident_context():
    return IncidentContext(
        incident_id=INCIDENT_ID,
        service_name="demo-api",
        incident_kind="elevated_error_rate",
        severity="critical",
        title="Elevated API error rate",
        first_observed_at=(OBSERVED_AT - timedelta(seconds=30)),
        last_observed_at=OBSERVED_AT,
    )


@pytest.fixture
def incident(incident_context):
    return Incident(
        id=incident_context.incident_id,
        service_name=incident_context.service_name,
        incident_kind=incident_context.incident_kind,
        severity=incident_context.severity,
        title=incident_context.title,
        status="open",
        first_observed_at=(incident_context.first_observed_at),
        last_observed_at=(incident_context.last_observed_at),
    )


@pytest.fixture
def completed_state(incident_context):
    state = initialize_investigation(incident_context)

    state["evidence"] = [
        EvidenceRecord(
            evidence_id="E1",
            source="prometheus",
            observed_at=OBSERVED_AT,
            summary="error_rate_percent=100%",
        )
    ]

    state["tool_calls_used"] = 1

    state["report"] = InvestigationReport(
        status="completed",
        summary="The API is experiencing widespread failures",
        hypotheses=[
            Hypothesis(
                statement="Elevated HTTP request failures",
                confidence="high",
                evidence_ids=["E1"],
            )
        ],
        recommended_actions=["Inspect upstream dependency health"],
        limitations=["Exact failing dependency is unknown"],
    )

    state["status"] = "completed"

    return state


def test_repository_loads_incident_context(
    incident,
    incident_context,
):
    session = Mock(spec=Session)

    session.get.return_value = incident

    repository = InvestigationRepository(session)

    result = repository.load_context(INCIDENT_ID)

    assert result == incident_context

    session.get.assert_called_once_with(
        Incident,
        INCIDENT_ID,
    )

    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_repository_rejects_missing_incident():
    session = Mock(spec=Session)

    session.get.return_value = None

    repository = InvestigationRepository(session)

    with pytest.raises(
        LookupError,
        match="Incident not found",
    ):
        repository.load_context(INCIDENT_ID)

    session.add.assert_not_called()


def test_repository_rejects_unclassified_legacy_incident(
    incident,
):
    incident.incident_kind = None
    incident.first_observed_at = None
    incident.last_observed_at = None

    session = Mock(spec=Session)

    session.get.return_value = incident

    repository = InvestigationRepository(session)

    with pytest.raises(
        ValueError,
        match="Incident lacks observation metadata",
    ):
        repository.load_context(INCIDENT_ID)

    session.add.assert_not_called()


def test_repository_stores_completed_investigation(
    incident_context,
    completed_state,
):
    session = Mock(spec=Session)

    repository = InvestigationRepository(session)

    investigation_id = repository.save_result(
        context=incident_context,
        state=completed_state,
        model_name=MODEL_NAME,
    )

    session.add.assert_called_once()

    investigation = session.add.call_args.args[0]

    assert isinstance(
        investigation,
        Investigation,
    )

    assert investigation.id == investigation_id
    assert isinstance(investigation_id, UUID)

    assert investigation.incident_id == INCIDENT_ID
    assert investigation.model_name == MODEL_NAME
    assert investigation.status == "completed"

    assert investigation.incident_context == (incident_context.model_dump(mode="json"))

    assert investigation.report == (completed_state["report"].model_dump(mode="json"))

    assert investigation.evidence == [
        record.model_dump(mode="json") for record in completed_state["evidence"]
    ]

    assert investigation.tool_calls_used == 1
    assert investigation.error_code is None
    assert investigation.error_stage is None

    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_repository_stores_inconclusive_investigation(
    incident_context,
):
    session = Mock(spec=Session)

    repository = InvestigationRepository(session)

    state = initialize_investigation(incident_context)

    state["status"] = "insufficient_evidence"

    state["report"] = InvestigationReport(
        status="insufficient_evidence",
        summary="No usable evidence collected",
        hypotheses=[],
        recommended_actions=["Retrieve additional evidence"],
        limitations=["Operational evidence unavailable"],
    )

    investigation_id = repository.save_result(
        context=incident_context,
        state=state,
        model_name=MODEL_NAME,
    )

    investigation = session.add.call_args.args[0]

    assert investigation.id == investigation_id

    assert investigation.status == "insufficient_evidence"

    assert investigation.evidence == []
    assert investigation.tool_calls_used == 0

    assert investigation.report["hypotheses"] == []

    assert investigation.error_code is None
    assert investigation.error_stage is None

    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "invalid_result",
    [
        "running_status",
        "mismatched_context",
        "unknown_evidence_reference",
        "invalid_tool_count",
        "missing_report",
    ],
)
def test_repository_rejects_invalid_investigation_results(
    incident_context,
    completed_state,
    invalid_result,
):
    session = Mock(spec=Session)

    repository = InvestigationRepository(session)

    if invalid_result == "running_status":
        completed_state["status"] = "running"

    elif invalid_result == "mismatched_context":
        completed_state["incident_context"] = incident_context.model_copy(
            update={
                "incident_id": UUID(int=1),
            }
        )

    elif invalid_result == "unknown_evidence_reference":
        completed_state["evidence"] = []

    elif invalid_result == "invalid_tool_count":
        completed_state["tool_calls_used"] = 3

    else:
        completed_state["report"] = None

    with pytest.raises(ValueError):
        repository.save_result(
            context=incident_context,
            state=completed_state,
            model_name=MODEL_NAME,
        )

    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_repository_stores_sanitized_execution_failure(
    incident_context,
):
    session = Mock(spec=Session)

    repository = InvestigationRepository(session)

    error = InvestigationExecutionError(
        code="provider_error",
        stage="reason",
    )

    investigation_id = repository.save_failure(
        context=incident_context,
        error=error,
        model_name=MODEL_NAME,
    )

    investigation = session.add.call_args.args[0]

    assert investigation.id == investigation_id

    assert investigation.incident_id == INCIDENT_ID
    assert investigation.model_name == MODEL_NAME

    assert investigation.status == "failed"
    assert investigation.report is None
    assert investigation.evidence == []
    assert investigation.tool_calls_used is None

    assert investigation.error_code == "provider_error"

    assert investigation.error_stage == "reason"

    session.commit.assert_not_called()


@pytest.fixture
def service_dependencies(
    incident,
    completed_state,
):
    read_session = Mock(spec=Session)

    read_session.get.return_value = incident

    write_session = Mock(spec=Session)

    factory = Mock(
        side_effect=[
            read_session,
            write_session,
        ]
    )

    agent = Mock(spec=InvestigationAgent)

    agent.investigate.return_value = completed_state

    service = InvestigationService(
        agent=agent,
        session_factory=factory,
        model_name=MODEL_NAME,
    )

    return Mock(
        service=service,
        agent=agent,
        factory=factory,
        read_session=read_session,
        write_session=write_session,
    )


def test_service_runs_agent_outside_database_session(
    service_dependencies,
    incident_context,
    completed_state,
):
    dependencies = service_dependencies

    def investigate(context):
        assert context == incident_context

        dependencies.read_session.close.assert_called_once()

        assert dependencies.factory.call_count == 1

        dependencies.write_session.add.assert_not_called()

        return completed_state

    dependencies.agent.investigate.side_effect = investigate

    investigation_id = dependencies.service.run(INCIDENT_ID)

    assert dependencies.factory.call_count == 2

    dependencies.agent.investigate.assert_called_once_with(incident_context)

    dependencies.read_session.commit.assert_not_called()

    dependencies.write_session.add.assert_called_once()

    investigation = dependencies.write_session.add.call_args.args[0]

    assert investigation.id == investigation_id
    assert investigation.status == "completed"

    dependencies.write_session.commit.assert_called_once()

    dependencies.write_session.close.assert_called_once()

    dependencies.write_session.rollback.assert_not_called()


def test_service_persists_handled_agent_failure(
    service_dependencies,
):
    dependencies = service_dependencies

    dependencies.agent.investigate.side_effect = InvestigationExecutionError(
        code="deadline_exceeded",
        stage="execute_tools",
    )

    investigation_id = dependencies.service.run(INCIDENT_ID)

    investigation = dependencies.write_session.add.call_args.args[0]

    assert investigation.id == investigation_id
    assert investigation.status == "failed"

    assert investigation.error_code == "deadline_exceeded"

    assert investigation.error_stage == "execute_tools"

    dependencies.read_session.close.assert_called_once()

    dependencies.write_session.commit.assert_called_once()

    dependencies.write_session.close.assert_called_once()


def test_service_propagates_unexpected_agent_error(
    service_dependencies,
):
    dependencies = service_dependencies

    dependencies.agent.investigate.side_effect = RuntimeError(
        "Unexpected internal failure"
    )

    with pytest.raises(
        RuntimeError,
        match="Unexpected internal failure",
    ):
        dependencies.service.run(INCIDENT_ID)

    dependencies.read_session.close.assert_called_once()

    dependencies.factory.assert_called_once()

    dependencies.write_session.add.assert_not_called()
    dependencies.write_session.commit.assert_not_called()


def test_service_rolls_back_failed_persistence(
    service_dependencies,
):
    dependencies = service_dependencies

    dependencies.write_session.commit.side_effect = RuntimeError(
        "Investigation persistence failed"
    )

    with pytest.raises(
        RuntimeError,
        match="Investigation persistence failed",
    ):
        dependencies.service.run(INCIDENT_ID)

    dependencies.write_session.add.assert_called_once()

    dependencies.write_session.rollback.assert_called_once()

    dependencies.write_session.close.assert_called_once()
