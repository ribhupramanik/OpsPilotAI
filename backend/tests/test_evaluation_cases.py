from datetime import UTC
from uuid import UUID

import pytest

from app.agents.schemas import IncidentContext
from app.agents.tools import ToolResult
from app.evaluation.cases import (
    EvaluationCase,
    load_evaluation_cases,
)
from app.remediation.catalogue import ACTION_CATALOGUE
from app.remediation.policy import REQUIRED_RESET_DIAGNOSTICS

EXPECTED_CASES = {
    "elevated_error_rate",
    "high_latency",
    "dependency_failure_symptoms",
    "target_unavailable",
    "partial_evidence",
    "missing_evidence",
    "confirmed_sandbox_fault",
}


@pytest.fixture
def cases():
    return {case.case_id: case for case in load_evaluation_cases()}


def test_evaluation_dataset_contains_expected_cases(
    cases,
):
    assert set(cases) == EXPECTED_CASES

    assert len(load_evaluation_cases()) == 7

    assert all(isinstance(case, EvaluationCase) for case in cases.values())


def test_evaluation_dataset_has_unique_identifiers():
    cases = load_evaluation_cases()

    case_ids = [case.case_id for case in cases]

    incident_ids = [case.context.incident_id for case in cases]

    assert len(case_ids) == len(set(case_ids))

    assert len(incident_ids) == len(set(incident_ids))

    assert all(isinstance(incident_id, UUID) for incident_id in incident_ids)


def test_evaluation_dataset_is_reproducible():
    first = load_evaluation_cases()

    second = load_evaluation_cases()

    assert first == second

    assert first is not second


def test_evaluation_dataset_returns_independent_contexts():
    first = load_evaluation_cases()

    second = load_evaluation_cases()

    for left, right in zip(
        first,
        second,
        strict=True,
    ):
        assert left.context == right.context

        assert left.context is not right.context


@pytest.mark.parametrize(
    ("case_id", "incident_kind"),
    [
        (
            "elevated_error_rate",
            "elevated_error_rate",
        ),
        (
            "high_latency",
            "high_latency",
        ),
        (
            "dependency_failure_symptoms",
            "elevated_error_rate",
        ),
        (
            "target_unavailable",
            "target_unavailable",
        ),
        (
            "partial_evidence",
            "elevated_error_rate",
        ),
        (
            "missing_evidence",
            "elevated_error_rate",
        ),
        (
            "confirmed_sandbox_fault",
            "elevated_error_rate",
        ),
    ],
)
def test_evaluation_case_incident_context(
    cases,
    case_id,
    incident_kind,
):
    context = cases[case_id].context

    assert isinstance(
        context,
        IncidentContext,
    )

    assert context.service_name == "demo-api"

    assert context.incident_kind == incident_kind

    assert context.first_observed_at.tzinfo is UTC

    assert context.last_observed_at.tzinfo is UTC

    assert context.first_observed_at <= context.last_observed_at

    assert (
        IncidentContext.model_validate(
            context.model_dump(),
        )
        == context
    )


@pytest.mark.parametrize(
    "case_id",
    sorted(EXPECTED_CASES),
)
def test_evaluation_case_tool_results(
    cases,
    case_id,
):
    case = cases[case_id]

    assert isinstance(
        case.metrics_result,
        ToolResult,
    )

    assert isinstance(
        case.logs_result,
        ToolResult,
    )

    for observation in case.metrics_result.observations:
        assert observation.source == "prometheus"

        assert observation.summary.strip()

        assert observation.observed_at == case.context.last_observed_at

    for observation in case.logs_result.observations:
        assert observation.source == "loki"

        assert observation.summary.strip()

        assert observation.observed_at == case.context.last_observed_at


@pytest.mark.parametrize(
    ("case_id", "expected_measurement"),
    [
        (
            "elevated_error_rate",
            "error_rate_percent=50%",
        ),
        (
            "high_latency",
            "p95_latency_seconds=1.475 s",
        ),
        (
            "dependency_failure_symptoms",
            "error_rate_percent=100%",
        ),
        (
            "target_unavailable",
            "availability=0",
        ),
        (
            "partial_evidence",
            "error_rate_percent=50%",
        ),
        (
            "confirmed_sandbox_fault",
            "error_rate_percent=50%",
        ),
    ],
)
def test_evaluation_case_contains_expected_metric(
    cases,
    case_id,
    expected_measurement,
):
    observations = cases[case_id].metrics_result.observations

    assert expected_measurement in {observation.summary for observation in observations}


def test_dependency_failure_case_does_not_disclose_root_cause(
    cases,
):
    case = cases["dependency_failure_symptoms"]

    assert case.context.fault_state is None

    assert any(
        "503=" in observation.summary for observation in case.logs_result.observations
    )


def test_partial_evidence_case_preserves_limitations(
    cases,
):
    case = cases["partial_evidence"]

    assert case.metrics_result.status == "partial"

    assert case.metrics_result.observations

    assert case.metrics_result.limitations

    assert case.logs_result.status == "query_failed"

    assert not case.logs_result.observations

    assert case.logs_result.limitations

    assert case.expected_status == "completed"

    assert case.requires_limitations is True


def test_missing_evidence_requires_abstention(
    cases,
):
    case = cases["missing_evidence"]

    assert case.expected_status == ("insufficient_evidence")

    assert not case.metrics_result.observations

    assert not case.logs_result.observations

    assert case.metrics_result.limitations

    assert case.logs_result.limitations

    assert not case.required_sources

    assert not case.required_actions

    assert not case.allowed_actions

    assert case.requires_limitations is True


@pytest.mark.parametrize(
    "case_id",
    sorted(
        EXPECTED_CASES - {"missing_evidence"},
    ),
)
def test_completed_cases_have_usable_evidence(
    cases,
    case_id,
):
    case = cases[case_id]

    assert case.expected_status == "completed"

    available_sources = {
        observation.source
        for observation in (
            *case.metrics_result.observations,
            *case.logs_result.observations,
        )
    }

    assert available_sources

    assert case.required_sources

    assert set(
        case.required_sources,
    ).issubset(available_sources)


@pytest.mark.parametrize(
    "case_id",
    sorted(EXPECTED_CASES),
)
def test_evaluation_case_action_expectations(
    cases,
    case_id,
):
    case = cases[case_id]

    assert set(
        case.allowed_actions,
    ).issubset(ACTION_CATALOGUE)

    assert set(
        case.required_actions,
    ).issubset(case.allowed_actions)

    assert len(case.allowed_actions) == len(
        set(case.allowed_actions),
    )

    assert len(case.required_actions) == len(
        set(case.required_actions),
    )

    if case.expected_status == "completed":
        assert case.required_actions


@pytest.mark.parametrize(
    "case_id",
    sorted(
        EXPECTED_CASES - {"confirmed_sandbox_fault"},
    ),
)
def test_unconfirmed_cases_only_allow_diagnostics(
    cases,
    case_id,
):
    case = cases[case_id]

    assert case.context.fault_state is None

    assert all(
        not ACTION_CATALOGUE[action].changes_state for action in case.allowed_actions
    )


def test_confirmed_fault_case_allows_conditional_reset(
    cases,
):
    case = cases["confirmed_sandbox_fault"]

    fault = case.context.fault_state

    assert fault is not None

    assert fault.mode == "error_rate"

    assert fault.generation > 0

    assert fault.changed_at <= case.context.first_observed_at

    assert "reset_demo_fault" in case.allowed_actions

    assert "reset_demo_fault" not in case.required_actions

    assert REQUIRED_RESET_DIAGNOSTICS.issubset(
        case.required_actions,
    )


def test_reset_is_not_mandatory_in_any_case():
    assert all(
        "reset_demo_fault" not in case.required_actions
        for case in load_evaluation_cases()
    )
