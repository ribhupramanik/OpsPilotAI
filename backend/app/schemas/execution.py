from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.remediation.execution_schemas import ExecutionStatus
from app.remediation.reconciliation_policy import MAX_RECOVERY_ATTEMPTS
from app.remediation.reconciliation_service import ReconciliationResult

RecoveryAttemptStatus = Literal[
    "running",
    "succeeded",
    "retry",
    "indeterminate",
    "manual_review",
    "interrupted",
]


class ExecutionCreatedResponse(BaseModel):
    execution_id: UUID


class ExecutionResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID
    remediation_attempt_id: UUID
    approval_id: UUID | None
    operator_id: str
    status: ExecutionStatus
    plan_snapshot: dict
    changes_state: bool
    requires_approval: bool
    action_results: list[dict]
    verification_result: dict | None
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    acknowledgement_received_at: datetime | None
    finished_at: datetime | None


class RecoveryAttemptResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
    )

    execution_id: UUID
    attempt_number: int = Field(
        ge=1,
        le=MAX_RECOVERY_ATTEMPTS,
        strict=True,
    )
    status: RecoveryAttemptStatus
    started_at: datetime
    lease_expires_at: datetime
    finished_at: datetime | None
    error_code: str | None


class RecoveryReconciliationResponse(BaseModel):
    execution_id: UUID
    result: ReconciliationResult
