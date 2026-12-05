from typing import get_args

import pytest
from pydantic import ValidationError

from app.remediation.execution_schemas import (
    ExecutionRequest,
    ExecutionStatus,
    validate_execution_transition,
)

FINGERPRINT = "a" * 64

EXECUTION_STATES = (
    "pending",
    "running",
    "pending_recovery",
    "succeeded",
    "failed",
    "blocked",
    "indeterminate",
)

ALLOWED_TRANSITIONS = {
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


def test_execution_request_accepts_valid_fingerprint():
    request = ExecutionRequest(
        review_fingerprint=FINGERPRINT,
    )

    assert request.review_fingerprint == FINGERPRINT

    assert request.model_dump() == {
        "review_fingerprint": FINGERPRINT,
    }


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"review_fingerprint": ""},
        {"review_fingerprint": "a" * 63},
        {"review_fingerprint": "a" * 65},
        {"review_fingerprint": "A" * 64},
        {"review_fingerprint": "g" * 64},
        {"review_fingerprint": None},
        {"review_fingerprint": 123},
    ],
)
def test_execution_request_rejects_invalid_fingerprint(
    payload,
):
    with pytest.raises(ValidationError):
        ExecutionRequest.model_validate(payload)


@pytest.mark.parametrize(
    "extra_field",
    [
        {"reviewer_id": "spoofed-operator"},
        {"approved": True},
        {"force": True},
        {"skip_verification": True},
        {"target_service": "production-api"},
        {"action": "reset_demo_fault"},
        {"command": "restart-service"},
        {"status": "succeeded"},
    ],
)
def test_execution_request_rejects_extra_fields(
    extra_field,
):
    with pytest.raises(ValidationError):
        ExecutionRequest.model_validate(
            {
                "review_fingerprint": FINGERPRINT,
                **extra_field,
            }
        )


@pytest.mark.parametrize(
    "current_status",
    EXECUTION_STATES,
)
@pytest.mark.parametrize(
    "next_status",
    EXECUTION_STATES,
)
def test_execution_state_transition_matrix(
    current_status,
    next_status,
):
    transition = (
        current_status,
        next_status,
    )

    if transition in ALLOWED_TRANSITIONS:
        validate_execution_transition(
            current_status,
            next_status,
        )

    else:
        with pytest.raises(
            ValueError,
            match="Invalid execution state transition",
        ):
            validate_execution_transition(
                current_status,
                next_status,
            )


@pytest.mark.parametrize(
    ("current_status", "next_status"),
    [
        ("unknown", "running"),
        ("pending", "unknown"),
        ("", "running"),
        ("running", ""),
    ],
)
def test_execution_rejects_unknown_states(
    current_status,
    next_status,
):
    with pytest.raises(
        ValueError,
        match="Invalid execution state transition",
    ):
        validate_execution_transition(
            current_status,
            next_status,
        )


def test_execution_status_contract_matches_lifecycle():
    assert set(get_args(ExecutionStatus)) == set(EXECUTION_STATES)
