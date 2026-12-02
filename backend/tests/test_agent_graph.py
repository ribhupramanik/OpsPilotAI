from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_groq import ChatGroq

from app.agents.graph import InvestigationAgent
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
