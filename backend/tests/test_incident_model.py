from sqlalchemy import CheckConstraint, DateTime, String, Uuid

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
        "incident_kind",
        "first_observed_at",
        "last_observed_at",
    }

    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.primary_key is True
    assert table.c.title.type.length == 255
    assert table.c.service_name.type.length == 100

    assert isinstance(table.c.incident_kind.type, String)
    assert table.c.incident_kind.type.length == 50

    for column in (
        table.c.description,
        table.c.incident_kind,
        table.c.first_observed_at,
        table.c.last_observed_at,
    ):
        assert column.nullable is True

    for column in (
        table.c.id,
        table.c.title,
        table.c.service_name,
        table.c.severity,
        table.c.status,
        table.c.created_at,
    ):
        assert column.nullable is False

    for column in (
        table.c.created_at,
        table.c.first_observed_at,
        table.c.last_observed_at,
    ):
        assert isinstance(column.type, DateTime)
        assert column.type.timezone is True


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
        "ck_incidents_valid_observations": (
            "(incident_kind IS NULL "
            "AND first_observed_at IS NULL "
            "AND last_observed_at IS NULL) "
            "OR "
            "(incident_kind IS NOT NULL "
            "AND first_observed_at IS NOT NULL "
            "AND last_observed_at IS NOT NULL "
            "AND first_observed_at <= last_observed_at)"
        ),
    }

    indexes = {index.name: index for index in table.indexes}

    assert set(indexes) == {
        "ix_incidents_service_name_status",
        "ix_incidents_created_at",
        "uq_incidents_active_service_kind",
    }

    service_status_index = indexes["ix_incidents_service_name_status"]

    assert service_status_index.unique is False

    assert list(service_status_index.columns.keys()) == [
        "service_name",
        "status",
    ]

    created_at_index = indexes["ix_incidents_created_at"]

    assert created_at_index.unique is False

    assert list(created_at_index.columns.keys()) == [
        "created_at",
    ]

    active_index = indexes["uq_incidents_active_service_kind"]

    assert active_index.unique is True

    assert list(active_index.columns.keys()) == [
        "service_name",
        "incident_kind",
    ]

    assert str(active_index.dialect_options["postgresql"]["where"]) == (
        "incident_kind IS NOT NULL AND status IN ('open', 'investigating')"
    )
