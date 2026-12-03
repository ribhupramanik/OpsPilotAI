from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.remediation.approval_schemas import (
    ApprovalDecision,
    ReviewFingerprint,
)
from app.schemas.investigation import InvestigationResponse
from app.schemas.remediation import RemediationResponse


class ApprovalCreatedResponse(BaseModel):
    approval_id: UUID


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID
    remediation_attempt_id: UUID
    reviewer_id: str
    decision: ApprovalDecision
    reason: str
    review_fingerprint: ReviewFingerprint
    fingerprint_version: int
    decided_at: datetime


class RemediationReviewResponse(BaseModel):
    attempt: RemediationResponse
    investigation: InvestigationResponse
    review_fingerprint: ReviewFingerprint
    fingerprint_version: int
    approval: ApprovalResponse | None
    approval_matches_current_review: bool | None
