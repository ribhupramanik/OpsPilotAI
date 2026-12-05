from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RemediationExecution(Base):
    __tablename__ = "remediation_executions"

    __table_args__ = (
        UniqueConstraint("remediation_attempt_id"),
        CheckConstraint(
            "status IN ("
            "'pending', 'running', 'pending_recovery', "
            "'succeeded', 'failed', 'blocked', 'indeterminate'"
            ")",
            name="valid_status",
        ),
        CheckConstraint(
            "char_length(btrim(operator_id)) > 0",
            name="nonblank_operator_id",
        ),
        CheckConstraint(
            "review_fingerprint ~ '^[0-9a-f]{64}$'",
            name="valid_review_fingerprint",
        ),
        CheckConstraint(
            "fingerprint_version = 1",
            name="valid_fingerprint_version",
        ),
        CheckConstraint(
            "jsonb_typeof(plan_snapshot) = 'object' "
            "AND jsonb_typeof(action_results) = 'array' "
            "AND ("
            "verification_result IS NULL "
            "OR jsonb_typeof(verification_result) = 'object'"
            ")",
            name="valid_json_structure",
        ),
        CheckConstraint(
            "changes_state IS NOT TRUE OR requires_approval IS TRUE",
            name="state_change_requires_approval",
        ),
        CheckConstraint(
            "(requires_approval IS TRUE "
            "AND approval_id IS NOT NULL) "
            "OR "
            "(requires_approval IS FALSE "
            "AND approval_id IS NULL)",
            name="valid_approval_requirement",
        ),
        CheckConstraint(
            "("
            "(status = 'pending' "
            "AND started_at IS NULL "
            "AND finished_at IS NULL) "
            "OR "
            "(status IN ('running', 'pending_recovery') "
            "AND started_at IS NOT NULL "
            "AND finished_at IS NULL) "
            "OR "
            "(status IN ('succeeded', 'failed', 'indeterminate') "
            "AND started_at IS NOT NULL "
            "AND finished_at IS NOT NULL) "
            "OR "
            "(status = 'blocked' "
            "AND finished_at IS NOT NULL)"
            ") "
            "AND (started_at IS NULL OR started_at >= created_at) "
            "AND (finished_at IS NULL OR finished_at >= created_at) "
            "AND ("
            "started_at IS NULL "
            "OR finished_at IS NULL "
            "OR finished_at >= started_at"
            ")",
            name="valid_execution_timestamps",
        ),
        CheckConstraint(
            "("
            "status IN ("
            "'pending', 'running', 'pending_recovery', 'succeeded'"
            ") "
            "AND error_code IS NULL"
            ") "
            "OR "
            "("
            "status IN ('failed', 'blocked', 'indeterminate') "
            "AND error_code IS NOT NULL "
            "AND char_length(btrim(error_code)) > 0"
            ")",
            name="valid_error_code",
        ),
        CheckConstraint(
            "status <> 'pending' "
            "OR ("
            "action_results = '[]'::jsonb "
            "AND verification_result IS NULL"
            ")",
            name="pending_requires_empty_results",
        ),
        CheckConstraint(
            "("
            "status <> 'pending_recovery' "
            "OR ("
            "acknowledgement_received_at IS NOT NULL "
            "AND verification_result IS NULL"
            ")"
            ") "
            "AND ("
            "acknowledgement_received_at IS NULL "
            "OR ("
            "status IN ("
            "'pending_recovery', 'succeeded', 'indeterminate'"
            ") "
            "AND changes_state IS TRUE "
            "AND requires_approval IS TRUE "
            "AND approval_id IS NOT NULL "
            "AND started_at IS NOT NULL "
            "AND acknowledgement_received_at >= started_at "
            "AND ("
            "finished_at IS NULL "
            "OR finished_at >= acknowledgement_received_at"
            ")"
            ")"
            ")",
            name="valid_recovery_context",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )

    remediation_attempt_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(
            "opspilot.remediation_attempts.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    approval_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "opspilot.remediation_approvals.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    operator_id: Mapped[str] = mapped_column(
        String(255),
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

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default="pending",
    )

    plan_snapshot: Mapped[dict] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    changes_state: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    requires_approval: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    action_results: Mapped[list[dict]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )

    verification_result: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    acknowledgement_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
