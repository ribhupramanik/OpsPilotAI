from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

OUTCOME_CONSTRAINT = (
    "(status IN ('completed', 'insufficient_evidence') "
    "AND report IS NOT NULL "
    "AND tool_calls_used IS NOT NULL "
    "AND error_code IS NULL "
    "AND error_stage IS NULL) "
    "OR "
    "(status = 'failed' "
    "AND report IS NULL "
    "AND tool_calls_used IS NULL "
    "AND error_code IS NOT NULL "
    "AND error_stage IS NOT NULL "
    "AND evidence = '[]'::jsonb)"
)


class Investigation(Base):
    __tablename__ = "investigations"

    __table_args__ = (
        CheckConstraint(
            "status IN ('completed', 'insufficient_evidence', 'failed')",
            name="valid_status",
        ),
        CheckConstraint(
            "tool_calls_used BETWEEN 0 AND 2",
            name="valid_tool_count",
        ),
        CheckConstraint(
            OUTCOME_CONSTRAINT,
            name="valid_outcome",
        ),
        CheckConstraint(
            "jsonb_typeof(incident_context) = 'object' "
            "AND jsonb_typeof(evidence) = 'array' "
            "AND (report IS NULL OR jsonb_typeof(report) = 'object')",
            name="valid_json_structure",
        ),
        CheckConstraint(
            "status != 'completed' OR jsonb_array_length(evidence) > 0",
            name="completed_requires_evidence",
        ),
        Index(None, "incident_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    incident_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "opspilot.incidents.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    model_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    incident_context: Mapped[dict] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    report: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    evidence: Mapped[list[dict]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    tool_calls_used: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    error_stage: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
