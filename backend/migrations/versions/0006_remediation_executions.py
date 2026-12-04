import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_remediation_executions"
down_revision = "0005_remediation_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remediation_executions",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "remediation_attempt_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "approval_id",
            sa.Uuid(),
            nullable=True,
        ),
        sa.Column(
            "operator_id",
            sa.String(length=255),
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
            "status",
            sa.String(length=30),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "plan_snapshot",
            postgresql.JSONB(none_as_null=True),
            nullable=False,
        ),
        sa.Column(
            "changes_state",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "requires_approval",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "action_results",
            postgresql.JSONB(none_as_null=True),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "verification_result",
            postgresql.JSONB(none_as_null=True),
            nullable=True,
        ),
        sa.Column(
            "error_code",
            sa.String(length=50),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "finished_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_remediation_executions"),
        ),
        sa.ForeignKeyConstraint(
            ["remediation_attempt_id"],
            ["opspilot.remediation_attempts.id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_remediation_executions_remediation_attempt_id_remediation_attempts"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["opspilot.remediation_approvals.id"],
            ondelete="RESTRICT",
            name=op.f("fk_remediation_executions_approval_id_remediation_approvals"),
        ),
        sa.UniqueConstraint(
            "remediation_attempt_id",
            name=op.f("uq_remediation_executions_remediation_attempt_id"),
        ),
        sa.CheckConstraint(
            "status IN ("
            "'pending', 'running', 'succeeded', "
            "'failed', 'blocked', 'indeterminate'"
            ")",
            name=op.f("ck_remediation_executions_valid_status"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(operator_id)) > 0",
            name=op.f("ck_remediation_executions_nonblank_operator_id"),
        ),
        sa.CheckConstraint(
            "review_fingerprint ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_remediation_executions_valid_review_fingerprint"),
        ),
        sa.CheckConstraint(
            "fingerprint_version = 1",
            name=op.f("ck_remediation_executions_valid_fingerprint_version"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(plan_snapshot) = 'object' "
            "AND jsonb_typeof(action_results) = 'array' "
            "AND ("
            "verification_result IS NULL "
            "OR jsonb_typeof(verification_result) = 'object'"
            ")",
            name=op.f("ck_remediation_executions_valid_json_structure"),
        ),
        sa.CheckConstraint(
            "changes_state IS NOT TRUE OR requires_approval IS TRUE",
            name=op.f("ck_remediation_executions_state_change_requires_approval"),
        ),
        sa.CheckConstraint(
            "(requires_approval IS TRUE "
            "AND approval_id IS NOT NULL) "
            "OR "
            "(requires_approval IS FALSE "
            "AND approval_id IS NULL)",
            name=op.f("ck_remediation_executions_valid_approval_requirement"),
        ),
        sa.CheckConstraint(
            "("
            "(status = 'pending' "
            "AND started_at IS NULL "
            "AND finished_at IS NULL) "
            "OR "
            "(status = 'running' "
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
            name=op.f("ck_remediation_executions_valid_execution_timestamps"),
        ),
        sa.CheckConstraint(
            "("
            "status IN ('pending', 'running', 'succeeded') "
            "AND error_code IS NULL"
            ") "
            "OR "
            "("
            "status IN ('failed', 'blocked', 'indeterminate') "
            "AND error_code IS NOT NULL "
            "AND char_length(btrim(error_code)) > 0"
            ")",
            name=op.f("ck_remediation_executions_valid_error_code"),
        ),
        sa.CheckConstraint(
            "status <> 'pending' "
            "OR ("
            "action_results = '[]'::jsonb "
            "AND verification_result IS NULL"
            ")",
            name=op.f("ck_remediation_executions_pending_requires_empty_results"),
        ),
        schema="opspilot",
    )

    op.execute(
        """
        CREATE FUNCTION opspilot.protect_execution_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status IS DISTINCT FROM 'pending' THEN
                    RAISE EXCEPTION
                        'Execution must begin in pending state'
                        USING ERRCODE = '55000';
                END IF;

                RETURN NEW;
            END IF;

            IF OLD.status IN (
                'succeeded',
                'failed',
                'blocked',
                'indeterminate'
            ) THEN
                RAISE EXCEPTION
                    'Terminal execution records are immutable'
                    USING ERRCODE = '55000';
            END IF;

            IF ROW(
                NEW.id,
                NEW.remediation_attempt_id,
                NEW.approval_id,
                NEW.operator_id,
                NEW.review_fingerprint,
                NEW.fingerprint_version,
                NEW.plan_snapshot,
                NEW.changes_state,
                NEW.requires_approval,
                NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.id,
                OLD.remediation_attempt_id,
                OLD.approval_id,
                OLD.operator_id,
                OLD.review_fingerprint,
                OLD.fingerprint_version,
                OLD.plan_snapshot,
                OLD.changes_state,
                OLD.requires_approval,
                OLD.created_at
            ) THEN
                RAISE EXCEPTION
                    'Execution reservation fields are immutable'
                    USING ERRCODE = '55000';
            END IF;

            IF OLD.status = 'pending' THEN
                IF NEW.status NOT IN ('running', 'blocked') THEN
                    RAISE EXCEPTION
                        'Invalid execution state transition'
                        USING ERRCODE = '55000';
                END IF;

                IF NEW.action_results IS DISTINCT FROM '[]'::jsonb
                    OR NEW.verification_result IS NOT NULL
                THEN
                    RAISE EXCEPTION
                        'Execution has not started'
                        USING ERRCODE = '55000';
                END IF;

                IF NEW.status = 'blocked'
                    AND NEW.started_at IS NOT NULL
                THEN
                    RAISE EXCEPTION
                        'Pending execution cannot acquire a start time when blocked'
                        USING ERRCODE = '55000';
                END IF;

            ELSIF OLD.status = 'running' THEN
                IF NEW.status NOT IN (
                    'running',
                    'succeeded',
                    'failed',
                    'blocked',
                    'indeterminate'
                ) THEN
                    RAISE EXCEPTION
                        'Invalid execution state transition'
                        USING ERRCODE = '55000';
                END IF;

                IF NEW.started_at IS DISTINCT FROM OLD.started_at THEN
                    RAISE EXCEPTION
                        'Execution start time is immutable'
                        USING ERRCODE = '55000';
                END IF;
            END IF;

            IF EXISTS (
                SELECT 1
                FROM jsonb_array_elements(OLD.action_results)
                    WITH ORDINALITY AS previous(result, position)
                WHERE
                    NEW.action_results -> ((previous.position - 1)::integer)
                    IS DISTINCT FROM previous.result
            ) THEN
                RAISE EXCEPTION
                    'Existing execution action results are immutable'
                    USING ERRCODE = '55000';
            END IF;

            IF OLD.verification_result IS NOT NULL
                AND NEW.verification_result
                    IS DISTINCT FROM OLD.verification_result
            THEN
                RAISE EXCEPTION
                    'Execution verification result is immutable'
                    USING ERRCODE = '55000';
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE TRIGGER remediation_executions_lifecycle
        BEFORE INSERT OR UPDATE
        ON opspilot.remediation_executions
        FOR EACH ROW
        EXECUTE FUNCTION opspilot.protect_execution_lifecycle();
        """
    )

    op.execute(
        """
        CREATE FUNCTION opspilot.prevent_execution_removal()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION
                'Execution audit records cannot be removed'
                USING ERRCODE = '55000';
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE TRIGGER remediation_executions_no_removal
        BEFORE DELETE OR TRUNCATE
        ON opspilot.remediation_executions
        FOR EACH STATEMENT
        EXECUTE FUNCTION opspilot.prevent_execution_removal();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER remediation_executions_no_removal
        ON opspilot.remediation_executions;
        """
    )

    op.execute(
        """
        DROP TRIGGER remediation_executions_lifecycle
        ON opspilot.remediation_executions;
        """
    )

    op.execute(
        """
        DROP FUNCTION opspilot.prevent_execution_removal();
        """
    )

    op.execute(
        """
        DROP FUNCTION opspilot.protect_execution_lifecycle();
        """
    )

    op.drop_table(
        "remediation_executions",
        schema="opspilot",
    )
