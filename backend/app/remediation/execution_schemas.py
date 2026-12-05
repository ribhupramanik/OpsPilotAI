from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.remediation.approval_schemas import ReviewFingerprint

ExecutionStatus = Literal[
    "pending",
    "running",
    "pending_recovery",
    "succeeded",
    "failed",
    "blocked",
    "indeterminate",
]


ALLOWED_EXECUTION_TRANSITIONS = frozenset(
    {
        ("pending", "running"),
        ("pending", "blocked"),
        ("running", "succeeded"),
        ("running", "failed"),
        ("running", "blocked"),
        ("running", "indeterminate"),
        ("running", "pending_recovery"),
        ("pending_recovery", "succeeded"),
        ("pending_recovery", "indeterminate"),
    }
)


class ExecutionRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )

    review_fingerprint: ReviewFingerprint


def validate_execution_transition(
    current_status: str,
    next_status: str,
) -> None:
    if (
        current_status,
        next_status,
    ) not in ALLOWED_EXECUTION_TRANSITIONS:
        raise ValueError("Invalid execution state transition")
