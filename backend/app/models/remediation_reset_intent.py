from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RemediationResetIntent(Base):
    __tablename__ = "remediation_reset_intents"

    __table_args__ = (
        UniqueConstraint(
            "fault_instance_id",
            "fault_generation",
        ),
        CheckConstraint(
            "fault_generation > 0",
            name="valid_fault_generation",
        ),
        CheckConstraint(
            "fault_mode IN ('error_rate', 'high_latency', 'dependency_failure')",
            name="valid_fault_mode",
        ),
        CheckConstraint(
            "action_index BETWEEN 2 AND 3",
            name="valid_action_index",
        ),
        CheckConstraint(
            "jsonb_typeof(evidence_snapshot) = 'object'",
            name="valid_evidence_object",
        ),
        CheckConstraint(
            "fault_changed_at + INTERVAL '75 seconds' "
            "<= evidence_evaluated_at "
            "AND fault_changed_at <= scraped_at "
            "AND scraped_at <= evidence_evaluated_at "
            "AND evidence_evaluated_at <= intended_at "
            "AND intended_at - scraped_at "
            "<= INTERVAL '15 seconds'",
            name="valid_evidence_timestamps",
        ),
    )

    execution_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "opspilot.remediation_executions.id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    action_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    fault_instance_id: Mapped[UUID] = mapped_column(
        nullable=False,
    )

    fault_generation: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    fault_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    fault_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    evidence_evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    scraped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    evidence_snapshot: Mapped[dict] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    intended_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
