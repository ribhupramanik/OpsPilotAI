from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RemediationApproval(Base):
    __tablename__ = "remediation_approvals"

    __table_args__ = (
        UniqueConstraint(
            "remediation_attempt_id",
        ),
        CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name="valid_decision",
        ),
        CheckConstraint(
            "char_length(btrim(reviewer_id)) > 0",
            name="nonblank_reviewer_id",
        ),
        CheckConstraint(
            "char_length(btrim(reason)) > 0",
            name="nonblank_reason",
        ),
        CheckConstraint(
            "review_fingerprint ~ '^[0-9a-f]{64}$'",
            name="valid_review_fingerprint",
        ),
        CheckConstraint(
            "fingerprint_version = 1",
            name="valid_fingerprint_version",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    remediation_attempt_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "opspilot.remediation_attempts.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    reviewer_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    decision: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    review_fingerprint: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    fingerprint_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
