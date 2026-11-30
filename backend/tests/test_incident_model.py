from sqlalchemy import CheckConstraint, Uuid

from app.models import Incident
from app.models.base import Base


def test_incident_uses_shared_model_metadata():
    assert issubclass(Incident, Base)

    table = Incident.__table__

    assert table.name == "incidents"
    assert table.schema == "opspilot"
    assert table.metadata is Base.metadata

    assert Base.metadata.tables["opspilot.incidents"] is table


def test_incident_columns_and_nullability():
    table = Incident.__table__

    assert set(table.columns.keys()) == {
        "id",
        "title",
        "description",
        "service_name",
        "severity",
        "status",
        "created_at",
    }

    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.primary_key is True
    assert table.c.title.type.length == 255
    assert table.c.service_name.type.length == 100

    assert table.c.description.nullable is True

    for column in (
        table.c.id,
        table.c.title,
        table.c.service_name,
        table.c.severity,
        table.c.status,
        table.c.created_at,
    ):
        assert column.nullable is False

    assert table.c.created_at.type.timezone is True


def test_incident_defaults():
    table = Incident.__table__

    assert table.c.id.default.is_callable

    assert str(table.c.status.server_default.arg) == "open"

    assert str(table.c.created_at.server_default.arg) == "now()"


def test_incident_constraints_and_indexes():
    table = Incident.__table__

    constraints = {
        constraint.name: str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert table.primary_key.name == "pk_incidents"

    assert constraints == {
        "ck_incidents_valid_severity": (
            "severity IN ('low', 'medium', 'high', 'critical')"
        ),
        "ck_incidents_valid_status": (
            "status IN ('open', 'investigating', 'resolved')"
        ),
    }

    assert {index.name for index in table.indexes} == {
        "ix_incidents_service_name_status",
        "ix_incidents_created_at",
    }
