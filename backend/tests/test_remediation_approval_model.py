import pytest
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)

import app.models
from app.models.base import Base
from app.models.remediation_approval import RemediationApproval


def test_approval_model_is_registered():
    table = RemediationApproval.__table__

    assert table.name == "remediation_approvals"
    assert table.schema == "opspilot"

    assert Base.metadata.tables["opspilot.remediation_approvals"] is table

    assert app.models.RemediationApproval is RemediationApproval


def test_approval_model_has_uuid_primary_key():
    column = RemediationApproval.__table__.c.id

    assert isinstance(column.type, Uuid)
    assert column.type.as_uuid is True
    assert column.primary_key is True
    assert column.nullable is False
    assert column.default is not None
    assert column.default.is_callable


def test_approval_model_references_remediation_attempt():
    column = RemediationApproval.__table__.c.remediation_attempt_id

    assert isinstance(column.type, Uuid)
    assert column.type.as_uuid is True
    assert column.nullable is False

    foreign_keys = list(column.foreign_keys)

    assert len(foreign_keys) == 1

    foreign_key = foreign_keys[0]

    assert foreign_key.target_fullname == ("opspilot.remediation_attempts.id")

    assert foreign_key.ondelete == "RESTRICT"


def test_approval_model_allows_only_one_decision_per_attempt():
    constraints = [
        constraint
        for constraint in RemediationApproval.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        list(constraint.columns.keys()) == ["remediation_attempt_id"]
        for constraint in constraints
    )


def test_approval_model_requires_all_fields():
    columns = RemediationApproval.__table__.columns

    assert set(columns.keys()) == {
        "id",
        "remediation_attempt_id",
        "reviewer_id",
        "decision",
        "reason",
        "review_fingerprint",
        "fingerprint_version",
        "decided_at",
    }

    assert all(column.nullable is False for column in columns)


@pytest.mark.parametrize(
    ("field", "length"),
    [
        ("reviewer_id", 255),
        ("decision", 10),
        ("reason", 500),
        ("review_fingerprint", 64),
    ],
)
def test_approval_model_has_bounded_string_fields(
    field,
    length,
):
    column = RemediationApproval.__table__.c[field]

    assert isinstance(column.type, String)
    assert column.type.length == length


def test_approval_model_records_fingerprint_version():
    column = RemediationApproval.__table__.c.fingerprint_version

    assert isinstance(column.type, Integer)
    assert column.nullable is False


def test_approval_model_has_timezone_aware_decision_timestamp():
    column = RemediationApproval.__table__.c.decided_at

    assert isinstance(column.type, DateTime)
    assert column.type.timezone is True
    assert column.nullable is False
    assert column.server_default is not None


@pytest.mark.parametrize(
    ("constraint_name", "expression"),
    [
        (
            "valid_decision",
            "decision IN ('approved', 'rejected')",
        ),
        (
            "nonblank_reviewer_id",
            "char_length(btrim(reviewer_id)) > 0",
        ),
        (
            "nonblank_reason",
            "char_length(btrim(reason)) > 0",
        ),
        (
            "valid_review_fingerprint",
            "review_fingerprint ~ '^[0-9a-f]{64}$'",
        ),
        (
            "valid_fingerprint_version",
            "fingerprint_version = 1",
        ),
    ],
)
def test_approval_model_has_required_check_constraints(
    constraint_name,
    expression,
):
    constraints = [
        constraint
        for constraint in RemediationApproval.__table__.constraints
        if isinstance(constraint, CheckConstraint)
        and str(constraint.name).endswith(constraint_name)
    ]

    assert len(constraints) == 1

    assert expression in str(constraints[0].sqltext)
