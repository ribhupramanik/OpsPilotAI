import pytest
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)

from app import models
from app.models.base import Base

TABLE_NAME = "opspilot.remediation_recovery_attempts"


def recovery_attempt_table():
    table = Base.metadata.tables.get(TABLE_NAME)

    assert table is not None, "Recovery attempt table is not registered"

    return table


def test_recovery_attempt_model_is_exported():
    model = getattr(
        models,
        "RemediationRecoveryAttempt",
        None,
    )

    assert model is not None

    assert model.__table__ is recovery_attempt_table()

    assert "RemediationRecoveryAttempt" in models.__all__


def test_recovery_attempt_table_columns():
    table = recovery_attempt_table()

    assert set(table.columns.keys()) == {
        "execution_id",
        "attempt_number",
        "claim_token",
        "status",
        "started_at",
        "lease_expires_at",
        "finished_at",
        "error_code",
    }


@pytest.mark.parametrize(
    (
        "column_name",
        "column_type",
        "nullable",
        "length",
    ),
    [
        (
            "execution_id",
            Uuid,
            False,
            None,
        ),
        (
            "attempt_number",
            Integer,
            False,
            None,
        ),
        (
            "claim_token",
            Uuid,
            False,
            None,
        ),
        (
            "status",
            String,
            False,
            30,
        ),
        (
            "started_at",
            DateTime,
            False,
            None,
        ),
        (
            "lease_expires_at",
            DateTime,
            False,
            None,
        ),
        (
            "finished_at",
            DateTime,
            True,
            None,
        ),
        (
            "error_code",
            String,
            True,
            50,
        ),
    ],
)
def test_recovery_attempt_column_contract(
    column_name,
    column_type,
    nullable,
    length,
):
    table = recovery_attempt_table()

    column = table.columns[column_name]

    assert isinstance(
        column.type,
        column_type,
    )

    assert column.nullable is nullable

    if length is not None:
        assert column.type.length == length

    if column_type is DateTime:
        assert column.type.timezone is True

    if column_type is Uuid:
        assert column.type.as_uuid is True


def test_recovery_attempt_composite_primary_key():
    table = recovery_attempt_table()

    assert tuple(table.primary_key.columns.keys()) == (
        "execution_id",
        "attempt_number",
    )


def test_recovery_attempt_references_durable_reset_intent():
    table = recovery_attempt_table()

    foreign_keys = list(table.columns.execution_id.foreign_keys)

    assert len(foreign_keys) == 1

    foreign_key = foreign_keys[0]

    assert foreign_key.target_fullname == (
        "opspilot.remediation_reset_intents.execution_id"
    )

    assert foreign_key.ondelete == "RESTRICT"


def test_recovery_attempt_claim_token_is_unique():
    table = recovery_attempt_table()

    unique_constraints = [
        tuple(constraint.columns.keys())
        for constraint in table.constraints
        if isinstance(
            constraint,
            UniqueConstraint,
        )
    ]

    assert ("claim_token",) in unique_constraints


def test_recovery_attempt_allows_only_one_running_attempt():
    table = recovery_attempt_table()

    matching_indexes = [
        index
        for index in table.indexes
        if index.unique and tuple(index.columns.keys()) == ("execution_id",)
    ]

    assert len(matching_indexes) == 1

    index = matching_indexes[0]

    predicate = index.dialect_options["postgresql"]["where"]

    assert predicate is not None

    assert str(predicate) == "status = 'running'"


@pytest.mark.parametrize(
    ("constraint_name", "expected_expression"),
    [
        (
            "valid_attempt_number",
            "attempt_number BETWEEN 1 AND 5",
        ),
        (
            "valid_status",
            "status IN ("
            "'running', 'succeeded', 'retry', "
            "'indeterminate', 'manual_review', "
            "'interrupted'"
            ")",
        ),
        (
            "valid_timestamps",
            "lease_expires_at > started_at "
            "AND ("
            "(status = 'running' "
            "AND finished_at IS NULL) "
            "OR "
            "(status <> 'running' "
            "AND finished_at IS NOT NULL "
            "AND finished_at >= started_at)"
            ")",
        ),
        (
            "valid_error_code",
            "("
            "(status IN ('running', 'succeeded') "
            "AND error_code IS NULL) "
            "OR "
            "(status NOT IN ('running', 'succeeded') "
            "AND error_code IS NOT NULL "
            "AND error_code ~ '^[a-z][a-z0-9_]{0,49}$')"
            ")",
        ),
    ],
)
def test_recovery_attempt_check_constraints(
    constraint_name,
    expected_expression,
):
    table = recovery_attempt_table()

    constraints = {
        constraint.name: constraint
        for constraint in table.constraints
        if isinstance(
            constraint,
            CheckConstraint,
        )
    }

    full_name = f"ck_remediation_recovery_attempts_{constraint_name}"

    assert full_name in constraints

    expression = str(constraints[full_name].sqltext)

    assert " ".join(expression.split()) == (" ".join(expected_expression.split()))
