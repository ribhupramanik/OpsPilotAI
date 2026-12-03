from sqlalchemy import CheckConstraint
from sqlalchemy.dialects.postgresql import JSONB

from app.models.base import Base
from app.models.remediation import RemediationAttempt


def test_remediation_attempt_uses_expected_table():
    table = RemediationAttempt.__table__

    assert table.name == "remediation_attempts"
    assert table.schema == "opspilot"

    assert Base.metadata.tables["opspilot.remediation_attempts"] is table


def test_remediation_attempt_has_required_columns():
    columns = RemediationAttempt.__table__.columns

    required_columns = (
        "id",
        "investigation_id",
        "model_name",
        "status",
        "created_at",
    )

    for name in required_columns:
        assert columns[name].nullable is False

    assert columns["id"].primary_key is True


def test_remediation_attempt_has_nullable_outcome_columns():
    columns = RemediationAttempt.__table__.columns

    outcome_columns = (
        "plan",
        "abstention",
        "risk_level",
        "changes_state",
        "requires_approval",
        "error_code",
    )

    for name in outcome_columns:
        assert columns[name].nullable is True


def test_remediation_attempt_restricts_investigation_deletion():
    column = RemediationAttempt.__table__.columns["investigation_id"]

    foreign_keys = list(column.foreign_keys)

    assert len(foreign_keys) == 1

    foreign_key = foreign_keys[0]

    assert foreign_key.target_fullname == "opspilot.investigations.id"
    assert foreign_key.ondelete == "RESTRICT"


def test_remediation_attempt_stores_outcomes_as_jsonb():
    columns = RemediationAttempt.__table__.columns

    for name in ("plan", "abstention"):
        column_type = columns[name].type

        assert isinstance(column_type, JSONB)
        assert column_type.none_as_null is True


def test_remediation_attempt_has_timezone_aware_creation_timestamp():
    column = RemediationAttempt.__table__.columns["created_at"]

    assert column.type.timezone is True
    assert column.server_default is not None


def test_remediation_attempt_indexes_investigation_history():
    table = RemediationAttempt.__table__

    indexed_columns = {
        tuple(column.name for column in index.columns) for index in table.indexes
    }

    assert ("investigation_id", "created_at") in indexed_columns


def test_remediation_attempt_declares_outcome_constraints():
    table = RemediationAttempt.__table__

    constraint_names = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }

    required_constraints = (
        "valid_status",
        "valid_outcome",
        "valid_json_structure",
        "valid_risk_level",
        "state_change_requires_approval",
    )

    for name in required_constraints:
        assert any(
            constraint_name.endswith(name) for constraint_name in constraint_names
        )
