import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from groq import APIConnectionError, APIStatusError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, ToolMessage
from langchain_groq import ChatGroq
from langsmith.utils import tracing_is_enabled

from app.agents.graph import (
    REASONING_PROMPT,
    REPORT_PROMPT,
    InvestigationAgent,
    InvestigationExecutionError,
)
from app.agents.schemas import (
    Hypothesis,
    IncidentContext,
    InvestigationReport,
)
from app.agents.tools import (
    EvidenceObservation,
    InvestigationTools,
    ToolResult,
)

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
        incident_id=UUID("12345678-1234-4321-8765-123456789abc"),
        service_name="demo-api",
        incident_kind="elevated_error_rate",
        severity="critical",
        title="Elevated API error rate",
        first_observed_at=(OBSERVED_AT - timedelta(seconds=30)),
        last_observed_at=OBSERVED_AT,
    )


@pytest.fixture
def dependencies():
    model = Mock(spec=ChatGroq)

    reasoning_model = model.bind_tools.return_value

    report_model = model.with_structured_output.return_value

    tools = Mock(spec=InvestigationTools)

    tools.get_metrics.return_value = ToolResult(
        status="available",
        observations=(
            EvidenceObservation(
                source="prometheus",
                observed_at=OBSERVED_AT,
                summary="availability=1",
            ),
            EvidenceObservation(
                source="prometheus",
                observed_at=OBSERVED_AT,
                summary="error_rate_percent=100%",
            ),
        ),
        limitations=(),
    )

    tools.get_logs.return_value = ToolResult(
        status="available",
        observations=(
            EvidenceObservation(
                source="loki",
                observed_at=OBSERVED_AT,
                summary="HTTP status counts: 503=100",
            ),
        ),
        limitations=(),
    )

    report_model.invoke.return_value = InvestigationReport(
        status="completed",
        summary="The API is experiencing request failures",
        hypotheses=[
            Hypothesis(
                statement="Widespread HTTP request failures",
                confidence="high",
                evidence_ids=["E1"],
            )
        ],
        recommended_actions=["Inspect upstream dependency health"],
        limitations=["Exact failing dependency is unknown"],
    )

    agent = InvestigationAgent(
        model=model,
        tools=tools,
    )

    return Mock(
        agent=agent,
        model=model,
        reasoning_model=reasoning_model,
        report_model=report_model,
        tools=tools,
    )


def make_tool_call(name, call_id, args=None):
    return {
        "name": name,
        "args": args if args is not None else {},
        "id": call_id,
        "type": "tool_call",
    }


def request_tool(name, call_id, args=None):
    return AIMessage(
        content="",
        tool_calls=[
            make_tool_call(
                name,
                call_id,
                args,
            )
        ],
    )


def test_agent_binds_only_restricted_tools(
    dependencies,
):
    dependencies.model.bind_tools.assert_called_once()

    schemas = dependencies.model.bind_tools.call_args.args[0]

    assert {schema["function"]["name"] for schema in schemas} == {
        "get_metrics",
        "get_logs",
    }

    for schema in schemas:
        parameters = schema["function"]["parameters"]

        assert parameters["properties"] == {}
        assert parameters["additionalProperties"] is False

    dependencies.model.with_structured_output.assert_called_once_with(
        InvestigationReport,
        method="function_calling",
    )


@pytest.mark.parametrize(
    "first_tool, second_tool, expected_sources",
    [
        (
            "get_metrics",
            "get_logs",
            ["prometheus", "prometheus", "loki"],
        ),
        (
            "get_logs",
            "get_metrics",
            ["loki", "prometheus", "prometheus"],
        ),
    ],
)
def test_agent_dynamically_selects_tool_order(
    incident_context,
    dependencies,
    first_tool,
    second_tool,
    expected_sources,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool(first_tool, "call-1"),
        request_tool(second_tool, "call-2"),
    ]

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "completed"
    assert result["tool_calls_used"] == 2

    assert [evidence.source for evidence in result["evidence"]] == expected_sources

    assert [evidence.evidence_id for evidence in result["evidence"]] == [
        "E1",
        "E2",
        "E3",
    ]

    assert [tool_call[0] for tool_call in dependencies.tools.method_calls] == [
        first_tool,
        second_tool,
    ]

    dependencies.tools.get_metrics.assert_called_once_with(incident_context)

    dependencies.tools.get_logs.assert_called_once_with(incident_context)

    assert dependencies.reasoning_model.invoke.call_count == 2

    dependencies.report_model.invoke.assert_called_once()

    assert result["report"] == dependencies.report_model.invoke.return_value


def test_agent_can_finish_after_one_tool(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Sufficient operational evidence collected"),
    ]

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "completed"
    assert result["tool_calls_used"] == 1
    assert len(result["evidence"]) == 2

    dependencies.tools.get_metrics.assert_called_once_with(incident_context)

    dependencies.tools.get_logs.assert_not_called()

    dependencies.report_model.invoke.assert_called_once()

    second_invocation = dependencies.reasoning_model.invoke.call_args_list[1]

    messages = second_invocation.args[0]

    tool_messages = [
        message for message in messages if isinstance(message, ToolMessage)
    ]

    assert len(tool_messages) == 1

    assert tool_messages[0].tool_call_id == "call-1"

    assert "error_rate_percent=100%" in tool_messages[0].content
    assert "E1" in tool_messages[0].content
    assert "E2" in tool_messages[0].content


def test_agent_handles_multiple_tools_in_one_model_response(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            make_tool_call(
                "get_metrics",
                "call-1",
            ),
            make_tool_call(
                "get_logs",
                "call-2",
            ),
        ],
    )

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "completed"
    assert result["tool_calls_used"] == 2
    assert len(result["evidence"]) == 3

    tool_messages = [
        message for message in result["messages"] if isinstance(message, ToolMessage)
    ]

    assert [message.tool_call_id for message in tool_messages] == [
        "call-1",
        "call-2",
    ]

    dependencies.reasoning_model.invoke.assert_called_once()
    dependencies.report_model.invoke.assert_called_once()


def test_agent_cannot_conclude_without_evidence(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.return_value = AIMessage(
        content="The database has failed"
    )

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "insufficient_evidence"
    assert result["tool_calls_used"] == 0
    assert result["evidence"] == []

    report = result["report"]

    assert report.status == "insufficient_evidence"
    assert report.hypotheses == []
    assert report.limitations

    dependencies.tools.get_metrics.assert_not_called()
    dependencies.tools.get_logs.assert_not_called()

    dependencies.report_model.invoke.assert_not_called()


def test_agent_handles_unavailable_operational_evidence(
    incident_context,
    dependencies,
):
    dependencies.tools.get_metrics.return_value = ToolResult(
        status="unavailable",
        observations=(),
        limitations=("Prometheus evidence unavailable",),
    )

    dependencies.tools.get_logs.return_value = ToolResult(
        status="query_failed",
        observations=(),
        limitations=("Loki evidence retrieval failed",),
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        request_tool("get_logs", "call-2"),
    ]

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "insufficient_evidence"
    assert result["tool_calls_used"] == 2
    assert result["evidence"] == []

    report = result["report"]

    assert report.hypotheses == []

    assert "Prometheus evidence unavailable" in report.limitations

    assert "Loki evidence retrieval failed" in report.limitations

    dependencies.report_model.invoke.assert_not_called()


@pytest.mark.parametrize(
    "invalid_call",
    [
        make_tool_call(
            "execute_shell",
            "call-2",
            {"command": "unauthorized"},
        ),
        make_tool_call(
            "get_logs",
            "call-2",
            {"service_name": "another-service"},
        ),
    ],
)
def test_agent_rejects_invalid_tool_batches_before_execution(
    incident_context,
    dependencies,
    invalid_call,
):
    dependencies.reasoning_model.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            make_tool_call(
                "get_metrics",
                "call-1",
            ),
            invalid_call,
        ],
    )

    with pytest.raises(
        ValueError,
        match="Invalid investigation tool request",
    ):
        dependencies.agent.investigate(incident_context)

    dependencies.tools.get_metrics.assert_not_called()
    dependencies.tools.get_logs.assert_not_called()

    dependencies.report_model.invoke.assert_not_called()


def test_agent_rejects_repeated_tool_execution(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        request_tool("get_metrics", "call-2"),
    ]

    with pytest.raises(
        ValueError,
        match="Invalid investigation tool request",
    ):
        dependencies.agent.investigate(incident_context)

    dependencies.tools.get_metrics.assert_called_once_with(incident_context)

    dependencies.tools.get_logs.assert_not_called()

    dependencies.report_model.invoke.assert_not_called()


def test_agent_rejects_malformed_model_tool_calls(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.return_value = AIMessage(
        content="",
        invalid_tool_calls=[
            {
                "name": "get_metrics",
                "args": "{",
                "id": "call-invalid",
                "error": "Invalid JSON",
                "type": "invalid_tool_call",
            }
        ],
    )

    with pytest.raises(
        ValueError,
        match="Invalid investigation tool request",
    ):
        dependencies.agent.investigate(incident_context)

    dependencies.tools.get_metrics.assert_not_called()
    dependencies.tools.get_logs.assert_not_called()

    dependencies.report_model.invoke.assert_not_called()


def test_agent_rejects_fabricated_report_evidence(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    report = dependencies.report_model.invoke.return_value

    values = report.model_dump()

    values["hypotheses"][0]["evidence_ids"] = ["E999"]

    dependencies.report_model.invoke.return_value = InvestigationReport.model_validate(
        values
    )

    with pytest.raises(
        ValueError,
        match="Unknown evidence reference",
    ):
        dependencies.agent.investigate(incident_context)


def test_agent_rejects_non_ai_model_response(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.return_value = "Invalid model response"

    with pytest.raises(
        ValueError,
        match="Invalid investigation model response",
    ):
        dependencies.agent.investigate(incident_context)

    dependencies.tools.get_metrics.assert_not_called()
    dependencies.tools.get_logs.assert_not_called()


def test_agent_rejects_invalid_report_type(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    dependencies.report_model.invoke.return_value = {
        "summary": "Unvalidated report",
    }

    with pytest.raises(
        ValueError,
        match="Invalid investigation report",
    ):
        dependencies.agent.investigate(incident_context)


def test_agent_rejects_tool_budget_overflow(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            make_tool_call("get_metrics", "call-1"),
            make_tool_call("get_logs", "call-2"),
            make_tool_call("get_metrics", "call-3"),
        ],
    )

    with pytest.raises(
        ValueError,
        match="Invalid investigation tool request",
    ):
        dependencies.agent.investigate(incident_context)

    dependencies.tools.get_metrics.assert_not_called()
    dependencies.tools.get_logs.assert_not_called()


def test_agent_rejects_duplicate_tool_call_ids(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            make_tool_call("get_metrics", "call-1"),
            make_tool_call("get_logs", "call-1"),
        ],
    )

    with pytest.raises(
        ValueError,
        match="Invalid investigation tool request",
    ):
        dependencies.agent.investigate(incident_context)

    dependencies.tools.get_metrics.assert_not_called()
    dependencies.tools.get_logs.assert_not_called()


def test_agent_preserves_tool_evidence_limitations(
    incident_context,
    dependencies,
):
    dependencies.tools.get_metrics.return_value = ToolResult(
        status="partial",
        observations=(
            EvidenceObservation(
                source="prometheus",
                observed_at=OBSERVED_AT,
                summary="error_rate_percent=100%",
            ),
        ),
        limitations=("p95_latency_seconds: no_data",),
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "completed"

    assert "p95_latency_seconds: no_data" in result["report"].limitations

    assert "Exact failing dependency is unknown" in result["report"].limitations


@pytest.mark.parametrize(
    "stage",
    ["reason", "finalize"],
)
def test_provider_failures_are_sanitized(
    incident_context,
    dependencies,
    stage,
):
    sensitive_value = "sensitive-provider-error-details"

    error = APIConnectionError(
        message=sensitive_value,
        request=httpx.Request(
            "POST",
            "https://api.groq.com/openai/v1/chat/completions",
        ),
    )

    if stage == "reason":
        dependencies.reasoning_model.invoke.side_effect = error

    else:
        dependencies.reasoning_model.invoke.side_effect = [
            request_tool("get_metrics", "call-1"),
            AIMessage(content="Investigation complete"),
        ]

        dependencies.report_model.invoke.side_effect = error

    with pytest.raises(InvestigationExecutionError) as exc:
        dependencies.agent.investigate(incident_context)

    assert exc.value.code == "provider_error"
    assert exc.value.stage == stage

    assert sensitive_value not in str(exc.value)

    assert exc.value.__suppress_context__ is True

    dependencies.tools.get_logs.assert_not_called()

    if stage == "reason":
        dependencies.tools.get_metrics.assert_not_called()
        dependencies.report_model.invoke.assert_not_called()


def test_structured_output_parsing_failure_is_sanitized(
    incident_context,
    dependencies,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    sensitive_value = "invalid-sensitive-model-output"

    dependencies.report_model.invoke.side_effect = OutputParserException(
        sensitive_value
    )

    with pytest.raises(InvestigationExecutionError) as exc:
        dependencies.agent.investigate(incident_context)

    assert exc.value.code == "invalid_report"
    assert exc.value.stage == "finalize"

    assert sensitive_value not in str(exc.value)
    assert exc.value.__suppress_context__ is True


def test_unexpected_programming_errors_are_not_hidden(
    incident_context,
    dependencies,
):
    dependencies.tools.get_metrics.side_effect = RuntimeError(
        "Unexpected internal failure"
    )

    dependencies.reasoning_model.invoke.return_value = request_tool(
        "get_metrics", "call-1"
    )

    with pytest.raises(
        RuntimeError,
        match="Unexpected internal failure",
    ):
        dependencies.agent.investigate(incident_context)

    dependencies.report_model.invoke.assert_not_called()


def test_expired_reasoning_budget_prevents_tool_execution(
    incident_context,
    dependencies,
):
    clock = Mock(return_value=100.0)

    agent = InvestigationAgent(
        model=dependencies.model,
        tools=dependencies.tools,
        deadline_seconds=10.0,
        clock=clock,
    )

    def slow_reasoning(messages):
        clock.return_value = 111.0

        return request_tool(
            "get_metrics",
            "call-1",
        )

    dependencies.reasoning_model.invoke.side_effect = slow_reasoning

    with pytest.raises(InvestigationExecutionError) as exc:
        agent.investigate(incident_context)

    assert exc.value.code == "deadline_exceeded"
    assert exc.value.stage == "reason"

    dependencies.tools.get_metrics.assert_not_called()
    dependencies.tools.get_logs.assert_not_called()
    dependencies.report_model.invoke.assert_not_called()


def test_expired_tool_budget_prevents_remaining_operations(
    incident_context,
    dependencies,
):
    clock = Mock(return_value=100.0)

    agent = InvestigationAgent(
        model=dependencies.model,
        tools=dependencies.tools,
        deadline_seconds=10.0,
        clock=clock,
    )

    dependencies.reasoning_model.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            make_tool_call(
                "get_metrics",
                "call-1",
            ),
            make_tool_call(
                "get_logs",
                "call-2",
            ),
        ],
    )

    metrics_result = dependencies.tools.get_metrics.return_value

    def slow_metrics(context):
        clock.return_value = 111.0

        return metrics_result

    dependencies.tools.get_metrics.side_effect = slow_metrics

    with pytest.raises(InvestigationExecutionError) as exc:
        agent.investigate(incident_context)

    assert exc.value.code == "deadline_exceeded"
    assert exc.value.stage == "execute_tools"

    dependencies.tools.get_metrics.assert_called_once_with(incident_context)

    dependencies.tools.get_logs.assert_not_called()
    dependencies.report_model.invoke.assert_not_called()


def test_expired_report_budget_rejects_late_report(
    incident_context,
    dependencies,
):
    clock = Mock(return_value=100.0)

    agent = InvestigationAgent(
        model=dependencies.model,
        tools=dependencies.tools,
        deadline_seconds=10.0,
        clock=clock,
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    report = dependencies.report_model.invoke.return_value

    def slow_report(messages):
        clock.return_value = 111.0

        return report

    dependencies.report_model.invoke.side_effect = slow_report

    with pytest.raises(InvestigationExecutionError) as exc:
        agent.investigate(incident_context)

    assert exc.value.code == "deadline_exceeded"
    assert exc.value.stage == "finalize"

    dependencies.report_model.invoke.assert_called_once()


@pytest.mark.parametrize(
    "deadline",
    [
        0.0,
        -1.0,
        float("nan"),
        float("inf"),
        True,
        301.0,
    ],
)
def test_invalid_investigation_deadline_is_rejected(
    dependencies,
    deadline,
):
    with pytest.raises(ValueError):
        InvestigationAgent(
            model=dependencies.model,
            tools=dependencies.tools,
            deadline_seconds=deadline,
        )

    dependencies.reasoning_model.invoke.assert_not_called()


def test_each_investigation_has_independent_execution_budget(
    incident_context,
    dependencies,
):
    clock = Mock(return_value=100.0)

    agent = InvestigationAgent(
        model=dependencies.model,
        tools=dependencies.tools,
        deadline_seconds=10.0,
        clock=clock,
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    first = agent.investigate(incident_context)

    clock.return_value = 1000.0

    second = agent.investigate(incident_context)

    assert first["status"] == "completed"
    assert second["status"] == "completed"

    assert first["tool_calls_used"] == 1
    assert second["tool_calls_used"] == 1

    assert first["evidence"] == second["evidence"]

    assert first["evidence"] is not second["evidence"]

    assert dependencies.tools.get_metrics.call_count == 2


def test_agent_disables_tracing_during_execution(
    incident_context,
    dependencies,
    monkeypatch,
):
    trace_states = []

    reasoning_responses = iter(
        [
            request_tool("get_metrics", "call-1"),
            AIMessage(content="Investigation complete"),
        ]
    )

    metrics_result = dependencies.tools.get_metrics.return_value

    report = dependencies.report_model.invoke.return_value

    def reason(messages):
        monkeypatch.setenv(
            "LANGSMITH_TRACING",
            "true",
        )

        trace_states.append(tracing_is_enabled())

        return next(reasoning_responses)

    def get_metrics(context):
        trace_states.append(tracing_is_enabled())

        return metrics_result

    def finalize(messages):
        trace_states.append(tracing_is_enabled())

        return report

    dependencies.reasoning_model.invoke.side_effect = reason

    dependencies.tools.get_metrics.side_effect = get_metrics

    dependencies.report_model.invoke.side_effect = finalize

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "completed"

    assert trace_states == [
        False,
        False,
        False,
        False,
    ]


def test_reasoning_prompt_distinguishes_reachability_from_health():
    assert "Reachability does not establish application health" in REASONING_PROMPT


def test_reasoning_prompt_requires_baselines_for_trend_claims():
    assert "Do not infer trends or normality without a baseline" in REASONING_PROMPT


def test_reasoning_prompt_requires_missing_evidence_acknowledgement():
    assert "Identify missing evidence before drawing conclusions" in REASONING_PROMPT


def test_report_prompt_distinguishes_reachability_from_health():
    assert "Reachability does not establish application health" in REPORT_PROMPT


def test_report_prompt_prohibits_unsupported_metric_trends():
    assert "Do not infer trends or normality without a baseline" in REPORT_PROMPT


def test_report_prompt_requires_complete_evidence_references():
    assert (
        "Reference every evidence identifier needed to support each hypothesis"
        in REPORT_PROMPT
    )


def test_report_prompt_limits_confidence_for_unverified_causes():
    assert "Unverified root causes must not receive high confidence" in REPORT_PROMPT


def test_report_prompt_prohibits_unsupported_causal_claims():
    assert "Do not present unobserved mechanisms as established facts" in REPORT_PROMPT


def test_report_prompt_requires_explicit_causal_uncertainty():
    assert (
        "State when evidence cannot distinguish between possible causes"
        in REPORT_PROMPT
    )


def test_report_prompt_requires_diagnostic_recommendations():
    assert "Recommend diagnostic checks for missing evidence" in REPORT_PROMPT


def test_report_prompt_preserves_observation_window():
    assert (
        "Do not generalize a single observation to the entire incident" in REPORT_PROMPT
    )


def test_report_prompt_preserves_log_sampling_scope():
    assert (
        "Distinguish retrieved log records from total incident requests"
        in REPORT_PROMPT
    )


def test_report_prompt_defines_completed_status_contract():
    assert (
        "Use completed when at least one evidence-supported hypothesis exists"
        in REPORT_PROMPT
    )


def test_report_prompt_defines_insufficient_evidence_contract():
    assert (
        "For insufficient_evidence, hypotheses must be an empty list" in REPORT_PROMPT
    )


def test_report_prompt_requires_insufficient_evidence_limitations():
    assert "For insufficient_evidence, provide at least one limitation" in REPORT_PROMPT


def test_report_prompt_distinguishes_uncertainty_from_insufficient_evidence():
    assert (
        "Root cause uncertainty alone does not require insufficient_evidence"
        in REPORT_PROMPT
    )


@pytest.mark.parametrize(
    "provider_code",
    ["tool_use_failed", "json_validate_failed"],
)
def test_agent_recovers_from_report_generation_failure(
    incident_context,
    dependencies,
    provider_code,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    report = dependencies.report_model.invoke.return_value

    dependencies.report_model.invoke.side_effect = make_report_provider_error(
        400, provider_code
    )

    fallback = dependencies.model.bind.return_value

    fallback.invoke.return_value = AIMessage(
        content=report.model_dump_json(),
    )

    result = dependencies.agent.investigate(incident_context)

    assert result["status"] == "completed"
    assert result["report"] == report
    assert result["tool_calls_used"] == 1
    assert len(result["evidence"]) == 2

    dependencies.tools.get_metrics.assert_called_once_with(incident_context)

    dependencies.tools.get_logs.assert_not_called()

    dependencies.report_model.invoke.assert_called_once()
    fallback.invoke.assert_called_once()

    dependencies.model.bind.assert_called_once_with(
        response_format={"type": "json_object"},
    )

    primary_messages = dependencies.report_model.invoke.call_args.args[0]

    fallback_messages = fallback.invoke.call_args.args[0]

    assert json.loads(primary_messages[1].content) == json.loads(
        fallback_messages[1].content
    )

    payload = json.loads(fallback_messages[1].content)

    assert "measurement_context" in payload

    assert (
        payload["measurement_context"]["continuous_incident_coverage_established"]
        is False
    )

    assert set(payload["measurement_context"]["evidence_windows"]) == {"E1", "E2"}

    assert "JSON" in fallback_messages[0].content

    for field in InvestigationReport.model_fields:
        assert f'"{field}"' in fallback_messages[0].content


def make_report_provider_error(status_code, provider_code):
    return APIStatusError(
        "Synthetic provider failure",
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
            },
        },
    )


@pytest.mark.parametrize(
    "status_code, provider_code",
    [
        (400, "invalid_request_error"),
        (400, None),
        (401, "invalid_api_key"),
        (429, "rate_limit_exceeded"),
        (503, "service_unavailable"),
    ],
)
def test_agent_does_not_fallback_for_unclassified_provider_errors(
    incident_context,
    dependencies,
    status_code,
    provider_code,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    dependencies.report_model.invoke.side_effect = make_report_provider_error(
        status_code,
        provider_code,
    )

    with pytest.raises(InvestigationExecutionError) as exc:
        dependencies.agent.investigate(incident_context)

    assert exc.value.code == "provider_error"
    assert exc.value.stage == "finalize"
    assert exc.value.detail == f"http_{status_code}"

    dependencies.report_model.invoke.assert_called_once()

    dependencies.model.bind.return_value.invoke.assert_not_called()


@pytest.mark.parametrize(
    "fallback_outcome",
    [
        "malformed_json",
        "invalid_schema",
        "unknown_evidence",
        "provider_failure",
        "non_message",
        "non_text_content",
    ],
)
def test_agent_rejects_invalid_fallback_reports(
    incident_context,
    dependencies,
    fallback_outcome,
):
    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    dependencies.report_model.invoke.side_effect = make_report_provider_error(
        400,
        "tool_use_failed",
    )

    fallback = dependencies.model.bind.return_value

    expected_code = "invalid_report"

    if fallback_outcome == "malformed_json":
        fallback.invoke.return_value = AIMessage(
            content="invalid-sensitive-model-output",
        )

    elif fallback_outcome == "invalid_schema":
        fallback.invoke.return_value = AIMessage(
            content='{"status": "completed"}',
        )

    elif fallback_outcome == "unknown_evidence":
        values = dependencies.report_model.invoke.return_value.model_dump()

        values["hypotheses"][0]["evidence_ids"] = ["E999"]

        fallback.invoke.return_value = AIMessage(
            content=json.dumps(values),
        )

    elif fallback_outcome == "non_message":
        fallback.invoke.return_value = {
            "content": "invalid",
        }

    elif fallback_outcome == "non_text_content":
        fallback.invoke.return_value = AIMessage(
            content=[
                {
                    "type": "text",
                    "text": "invalid",
                },
            ],
        )

    else:
        fallback.invoke.side_effect = make_report_provider_error(
            503,
            "service_unavailable",
        )

        expected_code = "provider_error"

    with pytest.raises(InvestigationExecutionError) as exc:
        dependencies.agent.investigate(incident_context)

    assert exc.value.code == expected_code
    assert exc.value.stage == "finalize"

    if fallback_outcome == "provider_failure":
        assert exc.value.detail == "http_503"

    assert "invalid-sensitive-model-output" not in str(exc.value)

    dependencies.report_model.invoke.assert_called_once()
    fallback.invoke.assert_called_once()

    dependencies.tools.get_metrics.assert_called_once_with(incident_context)

    dependencies.tools.get_logs.assert_not_called()


def test_agent_prevents_fallback_after_deadline(
    incident_context,
    dependencies,
):
    clock = Mock(return_value=100.0)

    agent = InvestigationAgent(
        model=dependencies.model,
        tools=dependencies.tools,
        deadline_seconds=10.0,
        clock=clock,
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    def expired_report(messages):
        clock.return_value = 111.0

        raise make_report_provider_error(
            400,
            "tool_use_failed",
        )

    dependencies.report_model.invoke.side_effect = expired_report

    with pytest.raises(InvestigationExecutionError) as exc:
        agent.investigate(incident_context)

    assert exc.value.code == "deadline_exceeded"
    assert exc.value.stage == "finalize"

    dependencies.model.bind.return_value.invoke.assert_not_called()


def test_report_prompt_accounts_for_histogram_interpolation():
    prompt = REPORT_PROMPT.lower()

    assert "histogram" in prompt
    assert "interpolation" in prompt
    assert "bucket" in prompt
    assert "directly observed maximum" in prompt


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"code": "tool_use_failed"}, "tool_use_failed"),
        ({"code": "json_validate_failed"}, "json_validate_failed"),
        (None, None),
        ({"error": "malformed"}, None),
        ({"code": "unknown_error"}, None),
    ],
)
def test_report_fallback_classifies_provider_body(body, expected):
    from app.agents.graph import _report_fallback_code

    error = make_report_provider_error(400, None)
    error.body = body

    assert _report_fallback_code(error) == expected


def test_agent_rejects_fallback_report_after_deadline(
    incident_context,
    dependencies,
):
    clock = Mock(return_value=100.0)

    agent = InvestigationAgent(
        model=dependencies.model,
        tools=dependencies.tools,
        deadline_seconds=10.0,
        clock=clock,
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Investigation complete"),
    ]

    dependencies.report_model.invoke.side_effect = make_report_provider_error(
        400,
        "tool_use_failed",
    )

    report = dependencies.report_model.invoke.return_value

    fallback = dependencies.model.bind.return_value

    def late_fallback(messages):
        clock.return_value = 111.0

        return AIMessage(
            content=report.model_dump_json(),
        )

    fallback.invoke.side_effect = late_fallback

    with pytest.raises(InvestigationExecutionError) as exc:
        agent.investigate(incident_context)

    assert exc.value.code == "deadline_exceeded"
    assert exc.value.stage == "finalize"

    fallback.invoke.assert_called_once()


@pytest.mark.parametrize(
    "prompt",
    [
        REASONING_PROMPT,
        REPORT_PROMPT,
    ],
)
def test_investigation_prompt_prohibits_unsupported_traffic_extrapolation(
    prompt,
):
    assert (
        "Do not extrapolate a short-window request rate across the entire incident"
        in prompt
    )

    assert (
        "Do not estimate incident-wide request counts "
        "without incident-wide measurements" in prompt
    )

    assert "Do not infer missing requests from retrieved log counts alone" in prompt


def test_report_prompt_distinguishes_measurement_types():
    assert (
        "Distinguish instant observations from lookback-window estimates"
        in REPORT_PROMPT
    )

    assert (
        "Incident observation timestamps do not establish "
        "continuous measurement coverage" in REPORT_PROMPT
    )

    assert (
        "Do not treat histogram quantiles as exact request durations" in REPORT_PROMPT
    )


@pytest.mark.parametrize(
    "incident_span_seconds",
    [
        3600,
        30,
        0,
    ],
)
def test_report_payload_distinguishes_incident_and_measurement_windows(
    incident_context,
    dependencies,
    incident_span_seconds,
):
    context = incident_context.model_copy(
        update={
            "first_observed_at": (
                OBSERVED_AT - timedelta(seconds=incident_span_seconds)
            ),
        },
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        request_tool("get_logs", "call-2"),
    ]

    result = dependencies.agent.investigate(context)

    messages = dependencies.report_model.invoke.call_args.args[0]

    payload = json.loads(messages[1].content)

    measurement_context = payload["measurement_context"]

    assert (
        measurement_context["incident_observation_span_seconds"]
        == incident_span_seconds
    )

    assert measurement_context["continuous_incident_coverage_established"] is False

    windows = measurement_context["evidence_windows"]

    assert set(windows) == {"E1", "E2", "E3"}

    assert windows["E1"] == {
        "kind": "instant_reachability",
        "evaluated_at": OBSERVED_AT.isoformat(),
    }

    assert windows["E2"] == {
        "kind": "metric_lookback",
        "evaluated_at": OBSERVED_AT.isoformat(),
        "query_start_at": (OBSERVED_AT - timedelta(seconds=60)).isoformat(),
        "lookback_seconds": 60,
    }

    assert windows["E3"] == {
        "kind": "bounded_log_retrieval",
        "evaluated_at": OBSERVED_AT.isoformat(),
        "query_start_at": (OBSERVED_AT - timedelta(seconds=60)).isoformat(),
        "lookback_seconds": 60,
        "retrieval_limit": 100,
    }

    assert payload["evidence"] == [
        record.model_dump(mode="json") for record in result["evidence"]
    ]


def test_report_measurement_windows_use_individual_evidence_timestamps(
    incident_context,
    dependencies,
):
    logs_observed_at = OBSERVED_AT + timedelta(milliseconds=8)

    dependencies.tools.get_logs.return_value = ToolResult(
        status="available",
        observations=(
            EvidenceObservation(
                source="loki",
                observed_at=logs_observed_at,
                summary="47 order-request log records",
            ),
        ),
        limitations=(),
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        request_tool("get_logs", "call-2"),
    ]

    dependencies.agent.investigate(incident_context)

    messages = dependencies.report_model.invoke.call_args.args[0]

    payload = json.loads(messages[1].content)

    windows = payload["measurement_context"]["evidence_windows"]

    assert windows["E2"]["evaluated_at"] == OBSERVED_AT.isoformat()

    assert windows["E3"]["evaluated_at"] == logs_observed_at.isoformat()

    assert (
        windows["E3"]["query_start_at"]
        == (logs_observed_at - timedelta(seconds=60)).isoformat()
    )


def test_report_measurement_context_covers_all_supported_metrics(
    incident_context,
    dependencies,
):
    dependencies.tools.get_metrics.return_value = ToolResult(
        status="available",
        observations=tuple(
            EvidenceObservation(
                source="prometheus",
                observed_at=OBSERVED_AT,
                summary=summary,
            )
            for summary in (
                "availability=1",
                "request_rate=0.8 requests/s",
                "error_rate_percent=0%",
                "p95_latency_seconds=1.475 s",
                "unknown_metric=10",
            )
        ),
        limitations=(),
    )

    dependencies.reasoning_model.invoke.side_effect = [
        request_tool("get_metrics", "call-1"),
        AIMessage(content="Sufficient operational evidence collected"),
    ]

    dependencies.agent.investigate(incident_context)

    messages = dependencies.report_model.invoke.call_args.args[0]

    payload = json.loads(messages[1].content)

    windows = payload["measurement_context"]["evidence_windows"]

    assert windows["E1"]["kind"] == "instant_reachability"

    for evidence_id in ("E2", "E3", "E4"):
        assert windows[evidence_id]["kind"] == "metric_lookback"
        assert windows[evidence_id]["lookback_seconds"] == 60

    assert windows["E5"] == {
        "kind": "unknown",
        "evaluated_at": OBSERVED_AT.isoformat(),
    }


def test_report_prompt_requires_explicit_measurement_scope():
    assert "Use measurement_context as the authoritative query scope" in REPORT_PROMPT

    assert "Describe the measurement window explicitly in the summary" in REPORT_PROMPT

    assert (
        "Normal histogram interpolation is not an instrumentation fault"
        in REPORT_PROMPT
    )

    assert (
        "Do not present unsupported mechanisms as evidence-supported hypotheses"
        in REPORT_PROMPT
    )
