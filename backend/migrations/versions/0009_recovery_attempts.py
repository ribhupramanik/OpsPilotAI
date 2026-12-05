import sqlalchemy as sa
from alembic import op

revision = "0009_recovery_attempts"
down_revision = "0008_execution_recovery"
branch_labels = None
depends_on = None

TABLE = "remediation_recovery_attempts"
SCHEMA = "opspilot"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column(
            "execution_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "attempt_number",
            sa.Integer(),
            nullable=False,
            autoincrement=False,
        ),
        sa.Column(
            "claim_token",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "lease_expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "finished_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "error_code",
            sa.String(length=50),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint(
            "execution_id",
            "attempt_number",
        ),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            [
                "opspilot.remediation_reset_intents.execution_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("claim_token"),
        sa.CheckConstraint(
            "attempt_number BETWEEN 1 AND 5",
            name="valid_attempt_number",
        ),
        sa.CheckConstraint(
            "status IN ("
            "'running', 'succeeded', 'retry', "
            "'indeterminate', 'manual_review', "
            "'interrupted'"
            ")",
            name="valid_status",
        ),
        sa.CheckConstraint(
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
        sa.CheckConstraint(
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
        schema=SCHEMA,
    )

    op.create_index(
        "uq_recovery_attempts_running_execution",
        TABLE,
        ["execution_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text(
            "status = 'running'",
        ),
    )


def downgrade() -> None:
    op.execute(
        "LOCK TABLE opspilot.remediation_recovery_attempts IN ACCESS EXCLUSIVE MODE"
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM opspilot.remediation_recovery_attempts
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard persisted recovery attempt records'
                    USING ERRCODE = '55000';
            END IF;
        END;
        $$;
        """
    )

    op.drop_index(
        "uq_recovery_attempts_running_execution",
        table_name=TABLE,
        schema=SCHEMA,
    )

    op.drop_table(
        TABLE,
        schema=SCHEMA,
    )
