from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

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
