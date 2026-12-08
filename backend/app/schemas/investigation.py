from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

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


class InvestigationSummaryResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID
    incident_id: UUID
    incident_title: str
    service_name: str
    model_name: str
    status: InvestigationStatus
    created_at: datetime


class InvestigationListResponse(BaseModel):
    items: list[InvestigationSummaryResponse]

    limit: int = Field(
        ge=1,
        le=100,
    )

    offset: int = Field(
        ge=0,
    )
