from datetime import date, datetime

from pydantic import BaseModel, Field


class IncidentActivityPoint(BaseModel):
    date: date
    count: int = Field(ge=0)


class DashboardSummaryResponse(BaseModel):
    active_incidents: int = Field(ge=0)
    pending_approvals: int = Field(ge=0)
    active_recoveries: int = Field(ge=0)
    incident_activity: list[IncidentActivityPoint] = Field(
        min_length=7,
        max_length=7,
    )
    generated_at: datetime
