from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RemediationAttempt(Base):
    __tablename__ = "remediation_attempts"

    __table_args__ = (
        CheckConstraint(
            "status IN ('planned', 'abstained', 'failed')",
            name="valid_status",
        ),
        CheckConstraint(
            "("
            "status = 'planned' "
            "AND plan IS NOT NULL "
            "AND abstention IS NULL "
            "AND risk_level IS NOT NULL "
            "AND changes_state IS NOT NULL "
            "AND requires_approval IS NOT NULL "
            "AND error_code IS NULL"
            ") OR ("
            "status = 'abstained' "
            "AND plan IS NULL "
            "AND abstention IS NOT NULL "
            "AND risk_level IS NULL "
            "AND changes_state IS NULL "
            "AND requires_approval IS NULL "
            "AND error_code IS NULL"
            ") OR ("
            "status = 'failed' "
            "AND plan IS NULL "
            "AND abstention IS NULL "
            "AND risk_level IS NULL "
            "AND changes_state IS NULL "
            "AND requires_approval IS NULL "
            "AND error_code IS NOT NULL"
            ")",
            name="valid_outcome",
        ),
        CheckConstraint(
            "(plan IS NULL OR jsonb_typeof(plan) = 'object') "
            "AND "
            "(abstention IS NULL OR "
            "jsonb_typeof(abstention) = 'object')",
            name="valid_json_structure",
        ),
        CheckConstraint(
            "risk_level IS NULL OR risk_level IN ('low', 'medium', 'high')",
            name="valid_risk_level",
        ),
        CheckConstraint(
            "changes_state IS NOT TRUE OR requires_approval IS TRUE",
            name="state_change_requires_approval",
        ),
        Index(
            "ix_remediation_attempts_investigation_id_created_at",
            "investigation_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    investigation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "opspilot.investigations.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    model_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    plan: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    abstention: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    risk_level: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )

    changes_state: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
    )

    requires_approval: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
