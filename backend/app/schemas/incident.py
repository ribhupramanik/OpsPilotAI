from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

IncidentStatus = Literal[
    "open",
    "investigating",
    "resolved",
]


class IncidentResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID
    title: str
    description: str
    service_name: str
    severity: str
    status: IncidentStatus
    incident_kind: str | None
    first_observed_at: datetime | None
    last_observed_at: datetime | None
    created_at: datetime


class IncidentListResponse(BaseModel):
    items: list[IncidentResponse]
    limit: int
    offset: int
