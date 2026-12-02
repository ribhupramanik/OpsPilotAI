from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.agents.schemas import (
    EvidenceRecord,
    Hypothesis,
    IncidentContext,
    InvestigationReport,
    validate_report_evidence,
)
from app.agents.state import initialize_investigation

INCIDENT_ID = UUID("12345678-1234-4321-8765-123456789abc")

OBSERVED_AT = datetime(
    2026,
    12,
    2,
    7,
    0,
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
        first_observed_at=OBSERVED_AT,
        last_observed_at=OBSERVED_AT + timedelta(seconds=30),
    )


@pytest.fixture
def evidence():
    return EvidenceRecord(
        evidence_id="E1",
        source="prometheus",
        observed_at=OBSERVED_AT,
        summary="HTTP error rate is 100%",
    )


@pytest.fixture
def hypothesis():
    return Hypothesis(
        statement="The API is experiencing request failures",
        confidence="high",
        evidence_ids=["E1"],
    )


@pytest.fixture
def report(hypothesis):
    return InvestigationReport(
        status="completed",
        summary="Elevated HTTP error rate detected",
        hypotheses=[hypothesis],
        recommended_actions=["Inspect upstream dependency health"],
        limitations=["The exact failing dependency is unknown"],
    )


def test_incident_context_preserves_identity(
    incident_context,
):
    assert incident_context.incident_id == INCIDENT_ID

    assert incident_context.service_name == "demo-api"

    assert incident_context.incident_kind == "elevated_error_rate"

    assert incident_context.severity == "critical"

    assert incident_context.first_observed_at == OBSERVED_AT

    assert incident_context.last_observed_at == OBSERVED_AT + timedelta(seconds=30)


@pytest.mark.parametrize(
    "overrides",
    [
        {"incident_kind": "unsupported_kind"},
        {"service_name": "   "},
        {"severity": "unknown"},
        {"first_observed_at": OBSERVED_AT.replace(tzinfo=None)},
        {"last_observed_at": (OBSERVED_AT - timedelta(seconds=1))},
    ],
)
def test_invalid_incident_context_is_rejected(
    incident_context,
    overrides,
):
    values = incident_context.model_dump()

    values.update(overrides)

    with pytest.raises(ValidationError):
        IncidentContext.model_validate(values)


def test_evidence_preserves_source_and_observation(
    evidence,
):
    assert evidence.evidence_id == "E1"
    assert evidence.source == "prometheus"
    assert evidence.observed_at == OBSERVED_AT
    assert evidence.summary == "HTTP error rate is 100%"


@pytest.mark.parametrize(
    "overrides",
    [
        {"evidence_id": "invalid-id"},
        {"source": "untrusted-source"},
        {"summary": "   "},
    ],
)
def test_invalid_evidence_is_rejected(
    evidence,
    overrides,
):
    values = evidence.model_dump()

    values.update(overrides)

    with pytest.raises(ValidationError):
        EvidenceRecord.model_validate(values)


def test_completed_report_contains_structured_findings(
    report,
):
    assert report.status == "completed"

    assert len(report.hypotheses) == 1

    assert report.hypotheses[0].confidence == "high"

    assert report.hypotheses[0].evidence_ids == ["E1"]

    assert report.recommended_actions

    assert report.limitations


def test_completed_report_requires_hypotheses(
    report,
):
    values = report.model_dump()

    values["hypotheses"] = []

    with pytest.raises(ValidationError):
        InvestigationReport.model_validate(values)


def test_insufficient_evidence_report_is_supported():
    report = InvestigationReport(
        status="insufficient_evidence",
        summary="Unable to establish a supported hypothesis",
        hypotheses=[],
        recommended_actions=["Retrieve additional operational evidence"],
        limitations=["Prometheus and Loki are unavailable"],
    )

    assert report.status == "insufficient_evidence"

    assert report.hypotheses == []

    assert report.limitations


def test_insufficient_evidence_requires_limitations():
    with pytest.raises(ValidationError):
        InvestigationReport(
            status="insufficient_evidence",
            summary="Unable to investigate",
            hypotheses=[],
            recommended_actions=[],
            limitations=[],
        )


def test_insufficient_evidence_cannot_claim_supported_findings(
    hypothesis,
):
    with pytest.raises(ValidationError):
        InvestigationReport(
            status="insufficient_evidence",
            summary="Insufficient operational evidence",
            hypotheses=[hypothesis],
            recommended_actions=[],
            limitations=["Missing evidence"],
        )


def test_hypothesis_requires_evidence_references():
    with pytest.raises(ValidationError):
        Hypothesis(
            statement="The database is unavailable",
            confidence="high",
            evidence_ids=[],
        )


def test_report_accepts_existing_evidence_references(
    report,
    evidence,
):
    validate_report_evidence(
        report,
        [evidence],
    )


def test_report_rejects_unknown_evidence_references(
    report,
    evidence,
):
    values = report.model_dump()

    values["hypotheses"][0]["evidence_ids"] = ["E999"]

    invalid_report = InvestigationReport.model_validate(values)

    with pytest.raises(
        ValueError,
        match="Unknown evidence reference",
    ):
        validate_report_evidence(
            invalid_report,
            [evidence],
        )


def test_duplicate_evidence_identifiers_are_rejected(
    report,
    evidence,
):
    duplicate = evidence.model_copy(update={"summary": "A different observation"})

    with pytest.raises(
        ValueError,
        match="Duplicate evidence identifier",
    ):
        validate_report_evidence(
            report,
            [evidence, duplicate],
        )


def test_investigation_state_initialization(
    incident_context,
):
    state = initialize_investigation(incident_context)

    assert state["incident_context"] == incident_context

    assert state["messages"] == []
    assert state["evidence"] == []
    assert state["tool_calls_used"] == 0
    assert state["report"] is None
    assert state["status"] == "running"


def test_investigation_states_are_independent(
    incident_context,
    evidence,
):
    first = initialize_investigation(incident_context)

    second = initialize_investigation(incident_context)

    first["evidence"].append(evidence)
    first["tool_calls_used"] += 1

    assert second["evidence"] == []
    assert second["tool_calls_used"] == 0

    assert first["messages"] is not second["messages"]
