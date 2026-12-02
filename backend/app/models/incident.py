from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

ACTIVE_INCIDENT_PREDICATE = (
    "incident_kind IS NOT NULL AND status IN ('open', 'investigating')"
)

OBSERVATION_CONSTRAINT = (
    "(incident_kind IS NULL "
    "AND first_observed_at IS NULL "
    "AND last_observed_at IS NULL) "
    "OR "
    "(incident_kind IS NOT NULL "
    "AND first_observed_at IS NOT NULL "
    "AND last_observed_at IS NOT NULL "
    "AND first_observed_at <= last_observed_at)"
)


class Incident(Base):
    __tablename__ = "incidents"

    __table_args__ = (
        CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="valid_severity",
        ),
        CheckConstraint(
            "status IN ('open', 'investigating', 'resolved')",
            name="valid_status",
        ),
        CheckConstraint(
            OBSERVATION_CONSTRAINT,
            name="valid_observations",
        ),
        Index(None, "service_name", "status"),
        Index(None, "created_at"),
        Index(
            "uq_incidents_active_service_kind",
            "service_name",
            "incident_kind",
            unique=True,
            postgresql_where=text(ACTIVE_INCIDENT_PREDICATE),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    service_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    severity: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="open",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    incident_kind: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    first_observed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    last_observed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
