import json
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from groq import APIError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage
from langsmith.utils import tracing_is_enabled
from pydantic import ValidationError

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
        propose(planner)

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

    result = propose(planner)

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

    propose(planner)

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
