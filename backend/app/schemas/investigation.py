from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

InvestigationStatus = Literal[
    "completed",
    "insufficient_evidence",
    "failed",
]


class InvestigationCreatedResponse(BaseModel):
    investigation_id: UUID


class InvestigationResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID
    incident_id: UUID
    model_name: str
    status: InvestigationStatus
    incident_context: dict
    report: dict | None
    evidence: list[dict]
    tool_calls_used: int | None
    error_code: str | None
    error_stage: str | None
    created_at: datetime
