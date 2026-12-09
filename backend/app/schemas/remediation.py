from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.remediation.catalogue import RiskLevel

RemediationStatus = Literal[
    "planned",
    "abstained",
    "failed",
]


class RemediationCreatedResponse(BaseModel):
    attempt_id: UUID


class RemediationResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID
    investigation_id: UUID
    model_name: str
    status: RemediationStatus
    plan: dict | None
    abstention: dict | None
    risk_level: RiskLevel | None
    changes_state: bool | None
    requires_approval: bool | None
    error_code: str | None
    created_at: datetime


class RemediationSummaryResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID
    investigation_id: UUID
    incident_id: UUID
    incident_title: str
    service_name: str
    model_name: str
    status: RemediationStatus
    risk_level: RiskLevel | None
    changes_state: bool | None
    requires_approval: bool | None
    created_at: datetime


class RemediationListResponse(BaseModel):
    items: list[RemediationSummaryResponse]

    limit: int = Field(
        ge=1,
        le=100,
    )

    offset: int = Field(
        ge=0,
    )
