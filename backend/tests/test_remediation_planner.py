import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from groq import APIError, APIStatusError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langsmith.utils import tracing_is_enabled
from pydantic import ValidationError

from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
)
from app.remediation.planner import (
    PLANNING_PROMPT,
    RemediationAbstention,
    RemediationPlanner,
    RemediationPlanningError,
)
from app.remediation.schemas import (
    RemediationPlan,
    RemediationProposal,
)


def make_context(**overrides):
    observed_at = datetime(2026, 12, 2, 14, 36, tzinfo=UTC)

    values = {
        "incident_id": uuid4(),
        "service_name": "demo-api",
        "incident_kind": "elevated_error_rate",
        "severity": "critical",
        "title": "Elevated error rate",
        "first_observed_at": observed_at,
        "last_observed_at": observed_at,
    }

    values.update(overrides)

    return IncidentContext(**values)


def make_fault_context(
    *,
    mode="error_rate",
    incident_kind="elevated_error_rate",
    changed_seconds=-10,
):
    context = make_context(
        incident_kind=incident_kind,
    )

    return make_context(
        incident_kind=incident_kind,
        fault_state={
            "instance_id": uuid4(),
            "generation": 3,
            "mode": mode,
            "changed_at": (
                context.first_observed_at + timedelta(seconds=changed_seconds)
            ),
        },
    )


def make_evidence():
    return [
        EvidenceRecord(
            evidence_id="E1",
            source="prometheus",
            observed_at=datetime(2026, 12, 2, 14, 36, tzinfo=UTC),
            summary="error_rate_percent=100%",
        )
    ]


def make_report():
    return InvestigationReport(
        status="completed",
        summary="An elevated HTTP error rate was observed",
        hypotheses=[
            {
                "statement": ("The application may be rejecting requests"),
                "confidence": "low",
                "evidence_ids": ["E1"],
            }
        ],
        recommended_actions=[
            "Inspect the current service metrics",
        ],
        limitations=[
            "The root cause remains unconfirmed",
        ],
    )


def make_plan():
    return RemediationProposal(
        summary="Collect additional diagnostic evidence",
        actions=[
            {
                "action": "inspect_service_metrics",
                "target_service": "demo-api",
                "reason": "Determine whether errors are still occurring",
                "evidence_ids": ["E1"],
            }
        ],
        limitations=[
            "The underlying cause is not confirmed",
        ],
    )


def make_model():
    model = Mock()

    model.with_structured_output.return_value.invoke.return_value = make_plan()

    return model


def propose(planner, **overrides):
    values = {
        "context": make_context(),
        "report": make_report(),
        "evidence": make_evidence(),
    }

    values.update(overrides)

    return planner.propose(**values)


def test_planner_configures_structured_output_without_tools():
    model = make_model()

    RemediationPlanner(model=model)

    model.with_structured_output.assert_called_once_with(
        RemediationProposal,
        method="function_calling",
    )

    model.bind_tools.assert_not_called()


def test_planner_generates_structured_remediation_proposal():
    model = make_model()
    planner = RemediationPlanner(model=model)

    result = propose(planner)

    assert isinstance(result, RemediationPlan)
    assert result.actions[0].action == "inspect_service_metrics"

    model.with_structured_output.return_value.invoke.assert_called_once()


def test_planner_supplies_incident_report_and_evidence():
    model = make_model()
    planner = RemediationPlanner(model=model)

    propose(planner)

    messages = model.with_structured_output.return_value.invoke.call_args.args[0]

    assert len(messages) == 2
    assert isinstance(messages[0], SystemMessage)
    assert isinstance(messages[1], HumanMessage)

    payload = json.loads(messages[1].content)

    assert payload["incident_context"]["service_name"] == "demo-api"
    assert payload["report"]["status"] == "completed"
    assert payload["evidence"][0]["evidence_id"] == "E1"

    assert "incident_id" not in payload["incident_context"]
    assert "title" not in payload["incident_context"]


def test_planner_rejects_insufficient_evidence_report():
    model = make_model()
    planner = RemediationPlanner(model=model)

    report = InvestigationReport(
        status="insufficient_evidence",
        summary="Insufficient operational evidence",
        hypotheses=[],
        recommended_actions=[],
        limitations=["No reliable evidence available"],
    )

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner, report=report)

    assert error.value.code == "insufficient_evidence"

    model.with_structured_output.return_value.invoke.assert_not_called()


def test_planner_rejects_missing_evidence():
    model = make_model()
    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner, evidence=[])

    assert error.value.code == "insufficient_evidence"

    model.with_structured_output.return_value.invoke.assert_not_called()


def test_planner_rejects_unsupported_service():
    model = make_model()
    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(
            planner,
            context=make_context(service_name="production-api"),
        )

    assert error.value.code == "unsupported_service"

    model.with_structured_output.return_value.invoke.assert_not_called()


def test_planner_sanitizes_provider_failure():
    model = make_model()

    model.with_structured_output.return_value.invoke.side_effect = APIError(
        "Sensitive provider details",
        request=httpx.Request(
            "POST",
            "https://api.groq.com",
        ),
        body=None,
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner)

    assert error.value.code == "provider_error"
    assert "Sensitive provider details" not in str(error.value)


def test_planner_sanitizes_structured_output_failure():
    model = make_model()

    model.with_structured_output.return_value.invoke.side_effect = (
        OutputParserException("Sensitive generated content")
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner)

    assert error.value.code == "invalid_plan"
    assert "Sensitive generated content" not in str(error.value)


def test_planner_rejects_unexpected_output_type():
    model = make_model()

    model.with_structured_output.return_value.invoke.return_value = {
        "unexpected": "response",
    }

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner)

    assert error.value.code == "invalid_plan"


def test_planner_does_not_hide_programming_errors():
    model = make_model()

    model.with_structured_output.return_value.invoke.side_effect = RuntimeError(
        "Unexpected programming error"
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(
        RuntimeError,
        match="Unexpected programming error",
    ):
        propose(planner)


@pytest.mark.parametrize(
    "field",
    ["context", "report", "evidence"],
)
def test_planner_rejects_mutated_investigation_inputs(field):
    context = make_context()
    report = make_report()
    evidence = make_evidence()

    if field == "context":
        context.severity = "invalid"

    elif field == "report":
        report.hypotheses.clear()

    else:
        evidence[0].evidence_id = "invalid"

    model = make_model()
    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        planner.propose(
            context=context,
            report=report,
            evidence=evidence,
        )

    assert error.value.code == "invalid_input"

    model.with_structured_output.return_value.invoke.assert_not_called()


def test_planner_rejects_duplicate_investigation_evidence():
    evidence = make_evidence()

    evidence.append(evidence[0].model_copy())

    model = make_model()
    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner, evidence=evidence)

    assert error.value.code == "invalid_input"

    model.with_structured_output.return_value.invoke.assert_not_called()


def test_planner_rejects_unknown_investigation_evidence_reference():
    report = make_report()

    report.hypotheses[0].evidence_ids = ["E999"]

    model = make_model()
    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner, report=report)

    assert error.value.code == "invalid_input"

    model.with_structured_output.return_value.invoke.assert_not_called()


def test_planner_rejects_fabricated_action_evidence():
    plan = make_plan()

    plan.actions[0].evidence_ids = ["E999"]

    model = make_model()
    model.with_structured_output.return_value.invoke.return_value = plan

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner)

    assert error.value.code == "invalid_plan"


def test_planner_rejects_mutated_model_output():
    plan = make_plan()

    plan.actions[0].action = "execute_shell_command"

    model = make_model()
    model.with_structured_output.return_value.invoke.return_value = plan

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner)

    assert error.value.code == "invalid_plan"


def test_planner_rejects_policy_violating_plan():
    plan = RemediationProposal(
        summary="Reset the sandbox service",
        actions=[
            {
                "action": "reset_demo_fault",
                "target_service": "demo-api",
                "reason": "Attempt to restore normal operation",
                "evidence_ids": ["E1"],
            }
        ],
        limitations=["Root cause remains uncertain"],
    )

    model = make_model()
    model.with_structured_output.return_value.invoke.return_value = plan

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(
            planner,
            context=make_fault_context(),
        )
    assert error.value.code == "policy_rejected"


def test_planner_accepts_policy_compliant_reset_proposal():
    actions = [
        "check_service_health",
        "inspect_service_metrics",
        "reset_demo_fault",
    ]

    plan = RemediationProposal(
        summary="Inspect the service before conditional recovery",
        actions=[
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Investigate and recover the sandbox service",
                "evidence_ids": ["E1"],
            }
            for action in actions
        ],
        limitations=["Current failure conditions must be verified"],
    )

    model = make_model()
    model.with_structured_output.return_value.invoke.return_value = plan

    planner = RemediationPlanner(model=model)

    result = propose(
        planner,
        context=make_fault_context(),
    )

    assert [action.action for action in result.actions] == actions


def test_planner_sanitizes_pydantic_output_validation_failure():
    model = make_model()

    with pytest.raises(ValidationError) as validation_error:
        RemediationPlan.model_validate({})

    model.with_structured_output.return_value.invoke.side_effect = (
        validation_error.value
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner)

    assert error.value.code == "invalid_plan"


def test_planner_disables_tracing_during_inference(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")

    model = make_model()

    def invoke(messages):
        assert tracing_is_enabled() is False

        return make_plan()

    model.with_structured_output.return_value.invoke.side_effect = invoke

    planner = RemediationPlanner(model=model)

    result = propose(planner)

    assert isinstance(result, RemediationPlan)


def test_planner_supplies_trusted_action_catalogue():
    model = make_model()
    planner = RemediationPlanner(model=model)

    propose(
        planner,
        context=make_fault_context(),
    )

    messages = model.with_structured_output.return_value.invoke.call_args.args[0]

    payload = json.loads(messages[1].content)

    catalogue = {
        definition["action"]: definition for definition in payload["action_catalogue"]
    }

    assert set(catalogue) == {
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
        "reset_demo_fault",
    }

    assert catalogue["reset_demo_fault"]["changes_state"] is True
    assert catalogue["reset_demo_fault"]["requires_approval"] is True

    assert catalogue["reset_demo_fault"]["allowed_targets"] == ["demo-api"]


def test_planner_returns_explicit_abstention():
    model = make_model()

    model.with_structured_output.return_value.invoke.return_value = RemediationProposal(
        summary="No appropriate action can be proposed",
        actions=[],
        limitations=[
            "The available evidence does not justify an action",
        ],
    )

    planner = RemediationPlanner(model=model)

    result = propose(planner)

    assert isinstance(result, RemediationAbstention)
    assert result.summary == "No appropriate action can be proposed"
    assert result.limitations == ("The available evidence does not justify an action",)


def test_planner_abstention_does_not_evaluate_action_policy(
    monkeypatch,
):
    model = make_model()

    model.with_structured_output.return_value.invoke.return_value = RemediationProposal(
        summary="No safe action identified",
        actions=[],
        limitations=["Insufficient actionable evidence"],
    )

    planner = RemediationPlanner(model=model)

    evaluate = Mock(
        side_effect=AssertionError("Abstention must not reach action policy evaluation")
    )

    monkeypatch.setattr(
        planner._policy_engine,
        "evaluate",
        evaluate,
    )

    result = propose(planner)

    assert isinstance(result, RemediationAbstention)

    evaluate.assert_not_called()


def test_planner_rejects_mutated_abstention_without_limitations():
    proposal = RemediationProposal(
        summary="No appropriate action",
        actions=[],
        limitations=["Missing operational evidence"],
    )

    proposal.limitations.clear()

    model = make_model()

    model.with_structured_output.return_value.invoke.return_value = proposal

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as error:
        propose(planner)

    assert error.value.code == "invalid_plan"


FAULT_CONTEXT_CASES = [
    (None, "elevated_error_rate", -10, False),
    ("normal", "elevated_error_rate", -10, False),
    ("error_rate", "high_latency", -10, False),
    ("high_latency", "elevated_error_rate", -10, False),
    ("dependency_failure", "high_latency", -10, False),
    ("error_rate", "target_unavailable", -10, False),
    ("error_rate", "elevated_error_rate", 1, False),
    ("error_rate", "elevated_error_rate", 0, True),
    ("error_rate", "elevated_error_rate", -10, True),
    ("dependency_failure", "elevated_error_rate", -10, True),
    ("high_latency", "high_latency", -10, True),
]


def build_fault_context(
    mode,
    incident_kind,
    changed_seconds,
):
    if mode is None:
        return make_context(
            incident_kind=incident_kind,
        )

    return make_fault_context(
        mode=mode,
        incident_kind=incident_kind,
        changed_seconds=changed_seconds,
    )


def make_reset_proposal():
    return RemediationProposal(
        summary="Inspect the service before conditional recovery",
        actions=[
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Inspect and conditionally recover the service",
                "evidence_ids": ["E1"],
            }
            for action in (
                "check_service_health",
                "inspect_service_metrics",
                "reset_demo_fault",
            )
        ],
        limitations=[
            "Current fault conditions require independent verification",
        ],
    )


@pytest.mark.parametrize(
    ("mode", "incident_kind", "changed_seconds", "eligible"),
    FAULT_CONTEXT_CASES,
)
def test_planner_filters_catalogue_by_fault_context(
    mode,
    incident_kind,
    changed_seconds,
    eligible,
):
    context = build_fault_context(
        mode,
        incident_kind,
        changed_seconds,
    )

    model = make_model()

    planner = RemediationPlanner(
        model=model,
    )

    result = propose(
        planner,
        context=context,
    )

    messages = model.with_structured_output.return_value.invoke.call_args.args[0]

    payload = json.loads(
        messages[1].content,
    )

    actions = {definition["action"] for definition in payload["action_catalogue"]}

    expected = {
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
    }

    if eligible:
        expected.add("reset_demo_fault")

    assert actions == expected

    assert payload["sandbox_reset_candidate"] is eligible

    if context.fault_state is not None:
        assert payload["incident_context"]["fault_state"] == (
            context.fault_state.model_dump(mode="json")
        )
    else:
        assert "fault_state" not in payload["incident_context"]

    assert isinstance(result, RemediationPlan)

    assert [action.action for action in result.actions] == [
        "inspect_service_metrics",
    ]


@pytest.mark.parametrize(
    ("mode", "incident_kind", "changed_seconds", "eligible"),
    FAULT_CONTEXT_CASES,
)
def test_planner_enforces_contextual_reset_eligibility(
    mode,
    incident_kind,
    changed_seconds,
    eligible,
):
    context = build_fault_context(
        mode,
        incident_kind,
        changed_seconds,
    )

    model = make_model()

    model.with_structured_output.return_value.invoke.return_value = (
        make_reset_proposal()
    )

    planner = RemediationPlanner(
        model=model,
    )

    if eligible:
        result = propose(
            planner,
            context=context,
        )

        assert isinstance(
            result,
            RemediationPlan,
        )

        assert [action.action for action in result.actions] == [
            "check_service_health",
            "inspect_service_metrics",
            "reset_demo_fault",
        ]

    else:
        with pytest.raises(
            RemediationPlanningError,
        ) as captured:
            propose(
                planner,
                context=context,
            )

        assert captured.value.code == "policy_rejected"


def test_planner_recovers_from_structured_output_failure():
    model = make_model()

    invoke = model.with_structured_output.return_value.invoke

    invoke.side_effect = [
        OutputParserException(
            "Sensitive invalid generated content",
        ),
        make_plan(),
    ]

    planner = RemediationPlanner(
        model=model,
    )

    result = propose(planner)

    assert isinstance(result, RemediationPlan)

    assert invoke.call_count == 2

    initial_messages = invoke.call_args_list[0].args[0]

    corrected_messages = invoke.call_args_list[1].args[0]

    assert corrected_messages[:-1] == initial_messages

    assert isinstance(
        corrected_messages[-1],
        HumanMessage,
    )

    assert "Sensitive invalid generated content" not in str(
        corrected_messages,
    )

    assert "structured" in corrected_messages[-1].content.lower()


def test_planner_recovers_from_schema_validation_failure():
    model = make_model()

    with pytest.raises(ValidationError) as captured:
        RemediationProposal.model_validate({})

    invoke = model.with_structured_output.return_value.invoke

    invoke.side_effect = [
        captured.value,
        make_plan(),
    ]

    planner = RemediationPlanner(
        model=model,
    )

    result = propose(planner)

    assert isinstance(result, RemediationPlan)

    assert invoke.call_count == 2


def test_planner_bounds_structured_output_recovery():
    model = make_model()

    invoke = model.with_structured_output.return_value.invoke

    invoke.side_effect = OutputParserException(
        "Sensitive generated content",
    )

    planner = RemediationPlanner(
        model=model,
    )

    with pytest.raises(
        RemediationPlanningError,
    ) as captured:
        propose(planner)

    assert captured.value.code == "invalid_plan"

    assert captured.value.detail == "structured_output_error"

    assert invoke.call_count == 2

    assert "Sensitive generated content" not in str(
        captured.value,
    )


def test_planner_does_not_retry_provider_failure():
    model = make_model()

    invoke = model.with_structured_output.return_value.invoke

    invoke.side_effect = APIError(
        "Sensitive provider details",
        request=httpx.Request(
            "POST",
            "https://api.groq.com",
        ),
        body=None,
    )

    planner = RemediationPlanner(
        model=model,
    )

    with pytest.raises(
        RemediationPlanningError,
    ) as captured:
        propose(planner)

    assert captured.value.code == "provider_error"

    assert invoke.call_count == 1


def test_planner_revalidates_corrected_proposal():
    model = make_model()

    invoke = model.with_structured_output.return_value.invoke

    invoke.side_effect = [
        OutputParserException(
            "Invalid structured output",
        ),
        make_reset_proposal(),
    ]

    planner = RemediationPlanner(
        model=model,
    )

    with pytest.raises(
        RemediationPlanningError,
    ) as captured:
        propose(planner)

    assert captured.value.code == "policy_rejected"

    assert invoke.call_count == 2


def test_planner_does_not_retry_contextual_policy_rejection():
    model = make_model()

    invoke = model.with_structured_output.return_value.invoke

    invoke.return_value = make_reset_proposal()

    planner = RemediationPlanner(
        model=model,
    )

    with pytest.raises(
        RemediationPlanningError,
    ) as captured:
        propose(planner)

    assert captured.value.code == "policy_rejected"

    assert invoke.call_count == 1


def test_planner_prompt_preserves_operational_measurement_scope():

    assert (
        "Do not treat investigation-derived estimates as measured operational facts"
        in PLANNING_PROMPT
    )

    assert (
        "Respect the observation time and measurement scope of supporting evidence"
        in PLANNING_PROMPT
    )

    assert (
        "Do not extrapolate request rates or log counts across the incident duration"
        in PLANNING_PROMPT
    )


def test_planner_prompt_respects_diagnostic_capabilities():
    assert (
        "Do not claim capabilities beyond the supplied action descriptions"
        in PLANNING_PROMPT
    )

    assert (
        "Execution-time observations do not establish historical health"
        in PLANNING_PROMPT
    )

    assert (
        "Bounded log retrieval does not provide complete incident history"
        in PLANNING_PROMPT
    )

    assert (
        "Distinguish actions available for execution "
        "from additional diagnostic recommendations" in PLANNING_PROMPT
    )


def make_planner_provider_error(status_code, provider_code):
    return APIStatusError(
        "Sensitive provider failure",
        response=httpx.Response(
            status_code,
            request=httpx.Request(
                "POST",
                "https://api.groq.com/openai/v1/chat/completions",
            ),
        ),
        body={
            "error": {
                "code": provider_code,
                "message": "Sensitive generated content",
            },
        },
    )


@pytest.mark.parametrize(
    "provider_code",
    [
        "tool_use_failed",
        "json_validate_failed",
    ],
)
def test_planner_recovers_from_provider_structured_output_failure(
    provider_code,
):
    model = make_model()

    primary = model.with_structured_output.return_value
    fallback = model.bind.return_value

    primary.invoke.side_effect = make_planner_provider_error(
        400,
        provider_code,
    )

    fallback.invoke.return_value = AIMessage(
        content=make_plan().model_dump_json(),
    )

    planner = RemediationPlanner(model=model)

    result = propose(planner)

    assert isinstance(result, RemediationPlan)

    assert result.actions[0].action == "inspect_service_metrics"

    primary.invoke.assert_called_once()
    fallback.invoke.assert_called_once()

    model.bind.assert_called_once_with(
        response_format={"type": "json_object"},
    )

    primary_messages = primary.invoke.call_args.args[0]
    fallback_messages = fallback.invoke.call_args.args[0]

    assert json.loads(primary_messages[1].content) == json.loads(
        fallback_messages[1].content
    )

    assert PLANNING_PROMPT in fallback_messages[0].content

    for field in RemediationProposal.model_fields:
        assert f'"{field}"' in fallback_messages[0].content

    assert "Sensitive generated content" not in str(fallback_messages)
    assert "Sensitive provider failure" not in str(fallback_messages)


@pytest.mark.parametrize(
    ("status_code", "provider_code"),
    [
        (400, "invalid_request_error"),
        (400, None),
        (401, "invalid_api_key"),
        (429, "rate_limit_exceeded"),
        (503, "service_unavailable"),
        (503, "tool_use_failed"),
    ],
)
def test_planner_does_not_fallback_for_unclassified_provider_errors(
    status_code,
    provider_code,
):
    model = make_model()

    primary = model.with_structured_output.return_value

    primary.invoke.side_effect = make_planner_provider_error(
        status_code,
        provider_code,
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as captured:
        propose(planner)

    assert captured.value.code == "provider_error"
    assert captured.value.detail == f"http_{status_code}"

    primary.invoke.assert_called_once()
    model.bind.assert_not_called()

    assert "Sensitive generated content" not in str(captured.value)


@pytest.mark.parametrize(
    "content",
    [
        "not valid JSON",
        "{}",
        '{"summary": "Invalid proposal", "actions": []}',
    ],
)
def test_planner_rejects_invalid_json_fallback(content):
    model = make_model()

    primary = model.with_structured_output.return_value
    fallback = model.bind.return_value

    primary.invoke.side_effect = make_planner_provider_error(
        400,
        "tool_use_failed",
    )

    fallback.invoke.return_value = AIMessage(content=content)

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as captured:
        propose(planner)

    assert captured.value.code == "invalid_plan"

    primary.invoke.assert_called_once()
    fallback.invoke.assert_called_once()


def test_planner_fallback_cannot_bypass_reset_eligibility():
    model = make_model()

    primary = model.with_structured_output.return_value
    fallback = model.bind.return_value

    primary.invoke.side_effect = make_planner_provider_error(
        400,
        "json_validate_failed",
    )

    fallback.invoke.return_value = AIMessage(
        content=make_reset_proposal().model_dump_json(),
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as captured:
        propose(planner)

    assert captured.value.code == "policy_rejected"

    primary.invoke.assert_called_once()
    fallback.invoke.assert_called_once()


def test_planner_fallback_rejects_unknown_evidence_references():
    model = make_model()

    primary = model.with_structured_output.return_value
    fallback = model.bind.return_value

    primary.invoke.side_effect = make_planner_provider_error(
        400,
        "tool_use_failed",
    )

    proposal = make_plan()
    proposal.actions[0].evidence_ids = ["E999"]

    fallback.invoke.return_value = AIMessage(
        content=proposal.model_dump_json(),
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as captured:
        propose(planner)

    assert captured.value.code == "invalid_plan"
    assert captured.value.detail == "unknown_evidence_reference"

    primary.invoke.assert_called_once()
    fallback.invoke.assert_called_once()


def test_planner_does_not_retry_failed_json_fallback():
    model = make_model()

    primary = model.with_structured_output.return_value
    fallback = model.bind.return_value

    primary.invoke.side_effect = make_planner_provider_error(
        400,
        "tool_use_failed",
    )

    fallback.invoke.side_effect = make_planner_provider_error(
        429,
        "rate_limit_exceeded",
    )

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as captured:
        propose(planner)

    assert captured.value.code == "provider_error"
    assert captured.value.detail == "http_429"

    primary.invoke.assert_called_once()
    fallback.invoke.assert_called_once()


def test_planner_does_not_fallback_after_structured_correction():
    model = make_model()

    primary = model.with_structured_output.return_value

    primary.invoke.side_effect = [
        OutputParserException("Invalid structured output"),
        make_planner_provider_error(
            400,
            "tool_use_failed",
        ),
    ]

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as captured:
        propose(planner)

    assert captured.value.code == "provider_error"
    assert captured.value.detail == "http_400"

    assert primary.invoke.call_count == 2

    model.bind.assert_not_called()


@pytest.mark.parametrize(
    "response",
    [
        None,
        AIMessage(content=[{"type": "text", "text": "{}"}]),
    ],
)
def test_planner_rejects_unexpected_json_fallback_response(response):
    model = make_model()

    primary = model.with_structured_output.return_value
    fallback = model.bind.return_value

    primary.invoke.side_effect = make_planner_provider_error(
        400,
        "tool_use_failed",
    )

    fallback.invoke.return_value = response

    planner = RemediationPlanner(model=model)

    with pytest.raises(RemediationPlanningError) as captured:
        propose(planner)

    assert captured.value.code == "invalid_plan"
    assert captured.value.detail == "unexpected_output_type"

    primary.invoke.assert_called_once()
    fallback.invoke.assert_called_once()
