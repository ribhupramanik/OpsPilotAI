import pytest
from sqlalchemy import CheckConstraint, DateTime

from app.models.remediation_execution import RemediationExecution


def get_check_constraint(name):
    constraints = {
        constraint.name: constraint
        for constraint in RemediationExecution.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }

    matching = [
        constraint
        for constraint_name, constraint in constraints.items()
        if constraint_name == name or constraint_name.endswith(f"_{name}")
    ]

    assert len(matching) == 1, f"Expected exactly one check constraint: {name}"

    return " ".join(str(matching[0].sqltext).lower().split())


def test_execution_has_acknowledgement_received_at_column():
    columns = RemediationExecution.__table__.columns

    assert "acknowledgement_received_at" in columns

    column = columns["acknowledgement_received_at"]

    assert isinstance(column.type, DateTime)

    assert column.type.timezone is True

    assert column.nullable is True

    assert column.default is None

    assert column.server_default is None


@pytest.mark.parametrize(
    "constraint_name",
    [
        "valid_status",
        "valid_execution_timestamps",
        "valid_error_code",
    ],
)
def test_execution_constraints_support_pending_recovery(
    constraint_name,
):
    expression = get_check_constraint(
        constraint_name,
    )

    assert "'pending_recovery'" in expression


def test_execution_has_recovery_context_constraint():
    expression = get_check_constraint(
        "valid_recovery_context",
    )

    required_fragments = (
        "'pending_recovery'",
        "acknowledgement_received_at is not null",
        "acknowledgement_received_at >= started_at",
        "changes_state is true",
        "requires_approval is true",
        "approval_id is not null",
        "verification_result is null",
    )

    for fragment in required_fragments:
        assert fragment in expression
