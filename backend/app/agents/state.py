from typing import Annotated, Literal, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
)

InvestigationStatus = Literal[
    "running",
    "completed",
    "insufficient_evidence",
    "failed",
]


class InvestigationState(TypedDict):
    incident_context: IncidentContext

    messages: Annotated[
        list[BaseMessage],
        add_messages,
    ]

    evidence: list[EvidenceRecord]

    tool_calls_used: int

    report: InvestigationReport | None

    status: InvestigationStatus


def initialize_investigation(
    incident_context: IncidentContext,
) -> InvestigationState:
    return {
        "incident_context": incident_context,
        "messages": [],
        "evidence": [],
        "tool_calls_used": 0,
        "report": None,
        "status": "running",
    }
