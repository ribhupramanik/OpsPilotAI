import sqlalchemy as sa
from alembic import op

revision = "0005_remediation_approvals"
down_revision = "0004_create_remediation_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remediation_approvals",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "remediation_attempt_id",
            sa.Uuid(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "reviewer_id",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column(
            "decision",
            sa.String(length=10),
            nullable=False,
        ),
        sa.Column(
            "reason",
            sa.String(length=500),
            nullable=False,
        ),
        sa.Column(
            "review_fingerprint",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column(
            "fingerprint_version",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_remediation_approvals"),
        ),
        sa.ForeignKeyConstraint(
            ["remediation_attempt_id"],
            ["opspilot.remediation_attempts.id"],
            name=op.f(
                "fk_remediation_approvals_remediation_attempt_id_remediation_attempts"
            ),
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "remediation_attempt_id",
            name=op.f("uq_remediation_approvals_remediation_attempt_id"),
        ),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name=op.f("ck_remediation_approvals_valid_decision"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(reviewer_id)) > 0",
            name=op.f("ck_remediation_approvals_nonblank_reviewer_id"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(reason)) > 0",
            name=op.f("ck_remediation_approvals_nonblank_reason"),
        ),
        sa.CheckConstraint(
            "review_fingerprint ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_remediation_approvals_valid_review_fingerprint"),
        ),
        sa.CheckConstraint(
            "fingerprint_version = 1",
            name=op.f("ck_remediation_approvals_valid_fingerprint_version"),
        ),
        schema="opspilot",
    )

    op.execute(
        """
        CREATE FUNCTION opspilot.prevent_approval_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION
                'Remediation approval decisions are immutable'
                USING ERRCODE = '55000';
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE TRIGGER remediation_approvals_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE
        ON opspilot.remediation_approvals
        FOR EACH STATEMENT
        EXECUTE FUNCTION opspilot.prevent_approval_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER remediation_approvals_immutable
        ON opspilot.remediation_approvals
        """
    )

    op.execute(
        """
        DROP FUNCTION opspilot.prevent_approval_mutation()
        """
    )

    op.drop_table(
        "remediation_approvals",
        schema="opspilot",
    )
