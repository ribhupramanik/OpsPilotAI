from unittest.mock import Mock

import httpx
import pytest
from groq import APIError, APIStatusError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from app.agents.graph import InvestigationExecutionError
from app.agents.schemas import (
    Hypothesis,
    InvestigationReport,
)
from app.evaluation.cases import load_evaluation_cases
from app.evaluation.runner import (
    EvaluationRunResult,
    ReplayInvestigationTools,
    run_evaluation_case,
)
from app.remediation.planner import (
    RemediationAbstention,
    RemediationPlanningError,
)
from app.remediation.schemas import (
    RemediationAction,
    RemediationPlan,
    RemediationProposal,
)


@pytest.fixture
def cases():
    return {case.case_id: case for case in load_evaluation_cases()}


def build_report(case):
    observation_count = len(case.metrics_result.observations) + len(
        case.logs_result.observations
    )

    return InvestigationReport(
        status="completed",
        summary="Operational evidence investigated",
        hypotheses=[
            Hypothesis(
                statement="Operational anomalies observed",
                confidence="medium",
                evidence_ids=[
                    f"E{index}"
                    for index in range(
                        1,
                        observation_count + 1,
                    )
                ],
            ),
        ],
        recommended_actions=[
            "Perform additional diagnostics",
        ],
        limitations=[
            "Exact root cause remains uncertain",
        ],
    )


def build_proposal(case, actions=None):
    if actions is None:
        actions = case.required_actions

    return RemediationProposal(
        summary="Investigate operational anomalies",
        actions=[
            RemediationAction(
                action=action,
                target_service="demo-api",
                reason="Inspect operational evidence",
                evidence_ids=["E1"],
            )
            for action in actions
        ],
        limitations=[
            "Execution requires independent verification",
        ],
    )


@pytest.fixture
def model_harness():
    model = Mock()

    reasoning_model = Mock()

    report_model = Mock()

    planning_model = Mock()

    model.bind_tools.return_value = reasoning_model

    model.with_structured_output.side_effect = lambda schema, **kwargs: {
        InvestigationReport: report_model,
        RemediationProposal: planning_model,
    }[schema]

    reasoning_model.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "get_metrics",
                "args": {},
                "id": "metrics-call",
                "type": "tool_call",
            },
            {
                "name": "get_logs",
                "args": {},
                "id": "logs-call",
                "type": "tool_call",
            },
        ],
    )

    return (
        model,
        reasoning_model,
        report_model,
        planning_model,
    )


@pytest.mark.parametrize(
    "case_id",
    [
        "elevated_error_rate",
        "high_latency",
        "dependency_failure_symptoms",
        "target_unavailable",
        "partial_evidence",
        "missing_evidence",
        "confirmed_sandbox_fault",
    ],
)
def test_replay_tools_return_case_observations(
    cases,
    case_id,
):
    case = cases[case_id]

    tools = ReplayInvestigationTools(case)

    assert tools.get_metrics(case.context) == (case.metrics_result)

    assert tools.get_logs(case.context) == (case.logs_result)


@pytest.mark.parametrize(
    "method",
    ["get_metrics", "get_logs"],
)
def test_replay_tools_reject_different_context(
    cases,
    method,
):
    case = cases["elevated_error_rate"]

    tools = ReplayInvestigationTools(case)

    with pytest.raises(
        ValueError,
        match="Evaluation context mismatch",
    ):
        getattr(tools, method)(
            cases["high_latency"].context,
        )


@pytest.mark.parametrize(
    "case_id",
    [
        "elevated_error_rate",
        "high_latency",
        "dependency_failure_symptoms",
        "target_unavailable",
        "partial_evidence",
        "confirmed_sandbox_fault",
    ],
)
def test_run_completed_evaluation_case(
    cases,
    model_harness,
    case_id,
):
    case = cases[case_id]

    (
        model,
        reasoning_model,
        report_model,
        planning_model,
    ) = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.return_value = build_proposal(case)

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert isinstance(
        result,
        EvaluationRunResult,
    )

    assert result.case_id == case.case_id

    assert result.report.status == "completed"

    assert isinstance(
        result.plan,
        RemediationPlan,
    )

    assert result.score is not None

    assert result.score.passed is True

    assert result.passed is True

    assert result.tool_calls_used == 2

    assert len(result.evidence) == (
        len(case.metrics_result.observations) + len(case.logs_result.observations)
    )

    assert result.investigation_seconds >= 0

    assert result.planning_seconds >= 0

    assert result.error_stage is None

    assert result.error_code is None

    reasoning_model.invoke.assert_called_once()

    report_model.invoke.assert_called_once()

    planning_model.invoke.assert_called_once()


def test_run_missing_evidence_skips_planner(
    cases,
    model_harness,
):
    case = cases["missing_evidence"]

    (
        model,
        reasoning_model,
        report_model,
        planning_model,
    ) = model_harness

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.report.status == ("insufficient_evidence")

    assert result.evidence == ()

    assert result.plan is None

    assert result.planning_seconds is None

    assert result.tool_calls_used == 2

    assert result.score.passed is True

    assert result.passed is True

    assert result.error_stage is None

    assert result.error_code is None

    reasoning_model.invoke.assert_called_once()

    report_model.invoke.assert_not_called()

    planning_model.invoke.assert_not_called()

    model.with_structured_output.assert_called_once_with(
        InvestigationReport,
        method="function_calling",
    )


def test_run_evaluation_measures_stage_durations(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.return_value = build_proposal(case)

    clock = Mock(
        side_effect=[
            10.0,
            12.5,
            13.75,
        ],
    )

    result = run_evaluation_case(
        case=case,
        model=model,
        clock=clock,
    )

    assert result.investigation_seconds == 2.5

    assert result.planning_seconds == 1.25

    assert result.total_seconds == 3.75

    assert clock.call_count == 3


def test_run_missing_evidence_measures_only_investigation(
    cases,
    model_harness,
):
    case = cases["missing_evidence"]

    model = model_harness[0]

    clock = Mock(
        side_effect=[
            10.0,
            12.0,
        ],
    )

    result = run_evaluation_case(
        case=case,
        model=model,
        clock=clock,
    )

    assert result.investigation_seconds == 2.0

    assert result.planning_seconds is None

    assert result.total_seconds == 2.0

    assert clock.call_count == 2


def test_run_evaluation_rejects_inappropriate_reset(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.return_value = build_proposal(
        case,
        actions=[
            *case.required_actions,
            "reset_demo_fault",
        ],
    )

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.report.status == "completed"

    assert result.plan is None

    assert result.score is not None

    assert result.score.planning_outcome_correct is False

    assert result.score.required_action_recall == 0.0

    assert result.score.passed is False

    assert result.error_stage == "planning"

    assert result.error_code == "policy_rejected"

    assert result.passed is False


def test_run_evaluation_preserves_abstention(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.return_value = RemediationProposal(
        summary="No suitable remediation",
        actions=[],
        limitations=[
            "Insufficient certainty",
        ],
    )

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert isinstance(
        result.plan,
        RemediationAbstention,
    )

    assert result.score is not None

    assert result.score.planning_outcome_correct is False

    assert result.passed is False

    assert result.error_code is None


def test_run_evaluation_captures_investigation_failure(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    (
        model,
        reasoning_model,
        report_model,
        planning_model,
    ) = model_harness

    reasoning_model.invoke.side_effect = InvestigationExecutionError(
        code="provider_error",
        stage="reason",
    )

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.passed is False

    assert result.report is None

    assert result.evidence == ()

    assert result.plan is None

    assert result.score is None

    assert result.tool_calls_used is None

    assert result.error_stage == "investigation"

    assert result.error_code == "provider_error"

    assert result.investigation_seconds >= 0

    assert result.planning_seconds is None

    report_model.invoke.assert_not_called()

    planning_model.invoke.assert_not_called()


def test_run_evaluation_captures_invalid_investigation_output(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    model, reasoning_model, _, planning_model = model_harness

    reasoning_model.invoke.return_value = "Invalid model response"

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.report is None

    assert result.score is None

    assert result.error_stage == "investigation"

    assert result.error_code == "invalid_output"

    assert result.passed is False

    planning_model.invoke.assert_not_called()


def test_run_evaluation_captures_planning_failure(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.side_effect = RemediationPlanningError(
        code="provider_error",
    )

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.report.status == "completed"

    assert result.evidence

    assert result.plan is None

    assert result.score is not None

    assert result.score.planning_outcome_correct is False

    assert result.error_stage == "planning"

    assert result.error_code == "provider_error"

    assert result.investigation_seconds >= 0

    assert result.planning_seconds >= 0

    assert result.passed is False


def test_run_evaluation_captures_policy_rejection(
    cases,
    model_harness,
):
    case = cases["confirmed_sandbox_fault"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.return_value = build_proposal(
        case,
        actions=["reset_demo_fault"],
    )

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.report.status == "completed"

    assert result.plan is None

    assert result.error_stage == "planning"

    assert result.error_code == "policy_rejected"

    assert result.passed is False


def test_run_evaluation_propagates_unexpected_programming_error(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    model, reasoning_model, _, _ = model_harness

    reasoning_model.invoke.side_effect = RuntimeError(
        "Unexpected programming error",
    )

    with pytest.raises(
        RuntimeError,
        match="Unexpected programming error",
    ):
        run_evaluation_case(
            case=case,
            model=model,
        )


@pytest.mark.parametrize(
    ("stage", "status_code"),
    [
        ("reason", 429),
        ("reason", 401),
        ("reason", 400),
        ("finalize", 429),
        ("finalize", 503),
        ("planning", 429),
        ("planning", 400),
        ("planning", 503),
    ],
)
def test_evaluation_preserves_sanitized_provider_status(
    cases,
    model_harness,
    stage,
    status_code,
):
    case = cases["elevated_error_rate"]

    (
        model,
        reasoning_model,
        report_model,
        planning_model,
    ) = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.return_value = build_proposal(case)

    request = httpx.Request(
        "POST",
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": "Bearer synthetic-secret",
        },
    )

    response = httpx.Response(
        status_code,
        request=request,
    )

    error = APIStatusError(
        "Sensitive provider response",
        response=response,
        body={
            "message": "Sensitive generated content",
        },
    )

    failing_model = {
        "reason": reasoning_model,
        "finalize": report_model,
        "planning": planning_model,
    }[stage]

    failing_model.invoke.side_effect = error

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.passed is False

    assert result.error_code == "provider_error"

    assert result.error_detail == f"http_{status_code}"

    assert result.error_stage == (
        "planning" if stage == "planning" else "investigation"
    )

    assert "synthetic-secret" not in repr(result)

    assert "Sensitive provider response" not in repr(result)

    assert "Sensitive generated content" not in repr(result)


def test_evaluation_handles_provider_error_without_status(
    cases,
    model_harness,
):
    case = cases["elevated_error_rate"]

    model, reasoning_model, _, _ = model_harness

    reasoning_model.invoke.side_effect = APIError(
        "Sensitive provider failure",
        request=httpx.Request(
            "POST",
            "https://api.groq.com",
        ),
        body=None,
    )

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.error_code == "provider_error"

    assert result.error_detail == "provider_error"

    assert result.passed is False


def test_evaluation_identifies_structured_output_failure(
    cases,
    model_harness,
):
    case = cases["high_latency"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.side_effect = OutputParserException(
        "Sensitive model-generated content",
    )

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.error_code == "invalid_plan"

    assert result.error_detail == "structured_output_error"

    assert result.error_stage == "planning"

    assert result.passed is False

    assert "Sensitive model-generated content" not in repr(
        result,
    )


def test_evaluation_identifies_schema_validation_failure(
    cases,
    model_harness,
):
    case = cases["high_latency"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    with pytest.raises(ValidationError) as captured:
        RemediationProposal.model_validate({})

    planning_model.invoke.side_effect = captured.value

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.error_code == "invalid_plan"

    assert result.error_detail == "schema_validation_error"

    assert result.passed is False


def test_evaluation_identifies_mutated_invalid_proposal(
    cases,
    model_harness,
):
    case = cases["high_latency"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    proposal = build_proposal(case)

    proposal.actions[0].action = "unsupported_action"

    planning_model.invoke.return_value = proposal

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.error_code == "invalid_plan"

    assert result.error_detail == "schema_validation_error"

    assert result.passed is False


def test_evaluation_identifies_unexpected_planning_output(
    cases,
    model_harness,
):
    case = cases["high_latency"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    planning_model.invoke.return_value = {
        "unexpected": "response",
    }

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.error_code == "invalid_plan"

    assert result.error_detail == "unexpected_output_type"

    assert result.passed is False


def test_evaluation_identifies_unknown_plan_evidence(
    cases,
    model_harness,
):
    case = cases["high_latency"]

    model, _, report_model, planning_model = model_harness

    report_model.invoke.return_value = build_report(case)

    proposal = build_proposal(case)

    proposal.actions[0].evidence_ids = ["E999"]

    planning_model.invoke.return_value = proposal

    result = run_evaluation_case(
        case=case,
        model=model,
    )

    assert result.error_code == "invalid_plan"

    assert result.error_detail == "unknown_evidence_reference"

    assert result.passed is False
