import pytest
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Integer,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.models import RemediationExecution
from app.models.base import Base


@pytest.fixture
def table():
    return RemediationExecution.__table__


def test_execution_model_registered_in_metadata(table):
    assert table.name == "remediation_executions"
    assert table.schema == "opspilot"

    assert Base.metadata.tables["opspilot.remediation_executions"] is table


def test_execution_model_columns_and_nullability(table):
    required_columns = {
        "id",
        "remediation_attempt_id",
        "operator_id",
        "review_fingerprint",
        "fingerprint_version",
        "status",
        "plan_snapshot",
        "changes_state",
        "requires_approval",
        "action_results",
        "created_at",
    }

    nullable_columns = {
        "approval_id",
        "verification_result",
        "error_code",
        "started_at",
        "finished_at",
        "acknowledgement_received_at",
    }

    assert set(table.columns.keys()) == (required_columns | nullable_columns)

    for column_name in required_columns:
        assert table.c[column_name].nullable is False

    for column_name in nullable_columns:
        assert table.c[column_name].nullable is True


def test_execution_primary_key(table):
    column = table.c.id

    assert column.primary_key is True
    assert isinstance(column.type, Uuid)
    assert column.type.as_uuid is True
    assert column.default is not None
    assert callable(column.default.arg)


@pytest.mark.parametrize(
    ("column_name", "target"),
    [
        (
            "remediation_attempt_id",
            "opspilot.remediation_attempts.id",
        ),
        (
            "approval_id",
            "opspilot.remediation_approvals.id",
        ),
    ],
)
def test_execution_foreign_keys(
    table,
    column_name,
    target,
):
    column = table.c[column_name]

    assert isinstance(column.type, Uuid)
    assert len(column.foreign_keys) == 1

    foreign_key = next(iter(column.foreign_keys))

    assert foreign_key.target_fullname == target
    assert foreign_key.ondelete == "RESTRICT"


def test_execution_attempt_can_only_be_reserved_once(table):
    unique_constraints = {
        tuple(constraint.columns.keys())
        for constraint in table.constraints
        if isinstance(
            constraint,
            UniqueConstraint,
        )
    }

    assert ("remediation_attempt_id",) in unique_constraints


def test_execution_jsonb_columns(table):
    for column_name in (
        "plan_snapshot",
        "action_results",
        "verification_result",
    ):
        column = table.c[column_name]

        assert isinstance(column.type, JSONB)
        assert column.type.none_as_null is True


def test_execution_model_defaults(table):
    assert table.c.status.default.arg == "pending"

    assert table.c.status.server_default is not None

    assert table.c.action_results.default is not None

    assert callable(table.c.action_results.default.arg)

    assert table.c.action_results.server_default is not None

    assert table.c.created_at.server_default is not None

    assert table.c.started_at.server_default is None

    assert table.c.finished_at.server_default is None

    assert table.c.acknowledgement_received_at.default is None

    assert table.c.acknowledgement_received_at.server_default is None


@pytest.mark.parametrize(
    ("column_name", "length"),
    [
        ("operator_id", 255),
        ("review_fingerprint", 64),
        ("status", 30),
        ("error_code", 50),
    ],
)
def test_execution_string_column_lengths(
    table,
    column_name,
    length,
):
    assert table.c[column_name].type.length == length


@pytest.mark.parametrize(
    "column_name",
    [
        "created_at",
        "started_at",
        "finished_at",
        "acknowledgement_received_at",
    ],
)
def test_execution_timestamps_are_timezone_aware(
    table,
    column_name,
):
    assert table.c[column_name].type.timezone is True


def test_execution_policy_metadata_types(table):
    assert isinstance(
        table.c.changes_state.type,
        Boolean,
    )

    assert isinstance(
        table.c.requires_approval.type,
        Boolean,
    )

    assert isinstance(
        table.c.fingerprint_version.type,
        Integer,
    )


def test_execution_database_safety_constraints(table):
    constraint_names = {
        str(constraint.name)
        for constraint in table.constraints
        if isinstance(
            constraint,
            CheckConstraint,
        )
    }

    expected_constraints = {
        "valid_status",
        "nonblank_operator_id",
        "valid_review_fingerprint",
        "valid_fingerprint_version",
        "valid_json_structure",
        "state_change_requires_approval",
        "valid_approval_requirement",
        "valid_execution_timestamps",
        "valid_error_code",
        "pending_requires_empty_results",
        "valid_recovery_context",
    }

    for expected_name in expected_constraints:
        assert any(
            name == expected_name or name.endswith(f"_{expected_name}")
            for name in constraint_names
        ), expected_name
