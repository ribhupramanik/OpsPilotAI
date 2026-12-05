from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RemediationRecoveryAttempt(Base):
    __tablename__ = "remediation_recovery_attempts"

    __table_args__ = (
        UniqueConstraint("claim_token"),
        Index(
            "uq_recovery_attempts_running_execution",
            "execution_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
        CheckConstraint(
            "attempt_number BETWEEN 1 AND 5",
            name="valid_attempt_number",
        ),
        CheckConstraint(
            "status IN ("
            "'running', 'succeeded', 'retry', "
            "'indeterminate', 'manual_review', "
            "'interrupted'"
            ")",
            name="valid_status",
        ),
        CheckConstraint(
            "lease_expires_at > started_at "
            "AND ("
            "(status = 'running' "
            "AND finished_at IS NULL) "
            "OR "
            "(status <> 'running' "
            "AND finished_at IS NOT NULL "
            "AND finished_at >= started_at)"
            ")",
            name="valid_timestamps",
        ),
        CheckConstraint(
            "("
            "(status IN ('running', 'succeeded') "
            "AND error_code IS NULL) "
            "OR "
            "(status NOT IN ('running', 'succeeded') "
            "AND error_code IS NOT NULL "
            "AND error_code ~ '^[a-z][a-z0-9_]{0,49}$')"
            ")",
            name="valid_error_code",
        ),
    )

    execution_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(
            "opspilot.remediation_reset_intents.execution_id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    attempt_number: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
    )

    claim_token: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    lease_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
