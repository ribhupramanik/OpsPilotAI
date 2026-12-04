import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_remediation_reset_intents"
down_revision = "0006_remediation_executions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remediation_reset_intents",
        sa.Column(
            "execution_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "action_index",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "fault_instance_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "fault_generation",
            sa.BigInteger(),
            nullable=False,
        ),
        sa.Column(
            "fault_mode",
            sa.String(length=30),
            nullable=False,
        ),
        sa.Column(
            "fault_changed_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "evidence_evaluated_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "scraped_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "evidence_snapshot",
            postgresql.JSONB(none_as_null=True),
            nullable=False,
        ),
        sa.Column(
            "intended_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("execution_id"),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["opspilot.remediation_executions.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "fault_instance_id",
            "fault_generation",
        ),
        sa.CheckConstraint(
            "fault_generation > 0",
            name="valid_fault_generation",
        ),
        sa.CheckConstraint(
            "fault_mode IN ('error_rate', 'high_latency', 'dependency_failure')",
            name="valid_fault_mode",
        ),
        sa.CheckConstraint(
            "action_index BETWEEN 2 AND 3",
            name="valid_action_index",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(evidence_snapshot) = 'object'",
            name="valid_evidence_object",
        ),
        sa.CheckConstraint(
            "fault_changed_at + INTERVAL '75 seconds' "
            "<= evidence_evaluated_at "
            "AND fault_changed_at <= scraped_at "
            "AND scraped_at <= evidence_evaluated_at "
            "AND evidence_evaluated_at <= intended_at "
            "AND intended_at - scraped_at "
            "<= INTERVAL '15 seconds'",
            name="valid_evidence_timestamps",
        ),
        schema="opspilot",
    )

    op.execute(
        """
        CREATE FUNCTION opspilot.prevent_reset_intent_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION
                'Remediation reset intentions are immutable'
                USING ERRCODE = '55000';
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE TRIGGER prevent_reset_intent_mutation
        BEFORE UPDATE OR DELETE OR TRUNCATE
        ON opspilot.remediation_reset_intents
        FOR EACH STATEMENT
        EXECUTE FUNCTION
            opspilot.prevent_reset_intent_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER prevent_reset_intent_mutation
        ON opspilot.remediation_reset_intents
        """
    )

    op.execute(
        """
        DROP FUNCTION opspilot.prevent_reset_intent_mutation()
        """
    )

    op.drop_table(
        "remediation_reset_intents",
        schema="opspilot",
    )
