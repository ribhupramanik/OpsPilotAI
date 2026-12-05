import sqlalchemy as sa
from alembic import op

revision = "0008_execution_recovery"
down_revision = "0007_remediation_reset_intents"
branch_labels = None
depends_on = None

TABLE = "remediation_executions"
SCHEMA = "opspilot"

OLD_CONSTRAINTS = {
    "ck_remediation_executions_valid_error_code": (
        "(status IN ('pending', 'running', 'succeeded') AND error_code IS"
        " NULL) OR (status IN ('failed', 'blocked', 'indeterminate') AND "
        "error_code IS NOT NULL AND char_length(btrim(error_code)) > 0)"
    ),
    "ck_remediation_executions_valid_execution_timestamps": (
        "((status = 'pending' AND started_at IS NULL AND finished_at IS "
        "NULL) OR (status = 'running' AND started_at IS NOT NULL AND "
        "finished_at IS NULL) OR (status IN ('succeeded', 'failed', "
        "'indeterminate') AND started_at IS NOT NULL AND finished_at IS "
        "NOT NULL) OR (status = 'blocked' AND finished_at IS NOT NULL)) "
        "AND (started_at IS NULL OR started_at >= created_at) AND "
        "(finished_at IS NULL OR finished_at >= created_at) AND "
        "(started_at IS NULL OR finished_at IS NULL OR finished_at >= "
        "started_at)"
    ),
    "ck_remediation_executions_valid_status": (
        "status IN ('pending', 'running', 'succeeded', 'failed', "
        "'blocked', 'indeterminate')"
    ),
}

NEW_CONSTRAINTS = {
    "ck_remediation_executions_valid_error_code": (
        "(status IN ('pending', 'running', 'pending_recovery', "
        "'succeeded') AND error_code IS NULL) OR (status IN ('failed', "
        "'blocked', 'indeterminate') AND error_code IS NOT NULL AND "
        "char_length(btrim(error_code)) > 0)"
    ),
    "ck_remediation_executions_valid_execution_timestamps": (
        "((status = 'pending' AND started_at IS NULL AND finished_at IS "
        "NULL) OR (status IN ('running', 'pending_recovery') AND "
        "started_at IS NOT NULL AND finished_at IS NULL) OR (status IN "
        "('succeeded', 'failed', 'indeterminate') AND started_at IS NOT "
        "NULL AND finished_at IS NOT NULL) OR (status = 'blocked' AND "
        "finished_at IS NOT NULL)) AND (started_at IS NULL OR started_at "
        ">= created_at) AND (finished_at IS NULL OR finished_at >= "
        "created_at) AND (started_at IS NULL OR finished_at IS NULL OR "
        "finished_at >= started_at)"
    ),
    "ck_remediation_executions_valid_recovery_context": (
        "(status <> 'pending_recovery' OR (acknowledgement_received_at IS"
        " NOT NULL AND verification_result IS NULL)) AND "
        "(acknowledgement_received_at IS NULL OR (status IN "
        "('pending_recovery', 'succeeded', 'indeterminate') AND "
        "changes_state IS TRUE AND requires_approval IS TRUE AND "
        "approval_id IS NOT NULL AND started_at IS NOT NULL AND "
        "acknowledgement_received_at >= started_at AND (finished_at IS "
        "NULL OR finished_at >= acknowledgement_received_at)))"
    ),
    "ck_remediation_executions_valid_status": (
        "status IN ('pending', 'running', 'pending_recovery', "
        "'succeeded', 'failed', 'blocked', 'indeterminate')"
    ),
}

OLD_LIFECYCLE_SQL = """
CREATE OR REPLACE FUNCTION opspilot.protect_execution_lifecycle()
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

NEW_LIFECYCLE_SQL = """
CREATE OR REPLACE FUNCTION opspilot.protect_execution_lifecycle()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    reset_intent opspilot.remediation_reset_intents%ROWTYPE;
    reset_result jsonb;
    before_fault jsonb;
    after_fault jsonb;
    before_changed_at timestamptz;
    after_changed_at timestamptz;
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
            'pending_recovery',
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
    ELSIF OLD.status = 'pending_recovery' THEN
        IF NEW.status NOT IN ('succeeded', 'indeterminate')
            OR NEW.started_at IS DISTINCT FROM OLD.started_at
            OR NEW.action_results IS DISTINCT FROM OLD.action_results
        THEN
            RAISE EXCEPTION
                'Invalid recovery finalization transition'
                USING ERRCODE = '55000';
        END IF;

        IF NEW.status = 'succeeded' AND (
            NEW.verification_result ->> 'status'
                IS DISTINCT FROM 'verified'
            OR jsonb_typeof(
                NEW.verification_result -> 'evidence'
            ) IS DISTINCT FROM 'object'
            OR NEW.verification_result -> 'evidence' -> 'fault'
                IS DISTINCT FROM (
                    OLD.action_results -> -1 -> 'details' -> 'after'
                )
            OR NEW.finished_at IS NULL
            OR NEW.finished_at < GREATEST(
                OLD.acknowledgement_received_at,
                (
                    OLD.action_results -> -1
                    -> 'details' -> 'after' ->> 'changed_at'
                )::timestamptz
            ) + INTERVAL '75 seconds'
        ) THEN
            RAISE EXCEPTION
                'Successful recovery requires verification evidence'
                USING ERRCODE = '55000';
        END IF;
    END IF;

    IF OLD.status = 'running'
        AND NEW.status = 'succeeded'
        AND NEW.changes_state IS TRUE
    THEN
        RAISE EXCEPTION
            'State-changing execution must undergo recovery verification'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.acknowledgement_received_at
        IS DISTINCT FROM OLD.acknowledgement_received_at
        AND NOT (
            OLD.status = 'running'
            AND NEW.status = 'pending_recovery'
            AND OLD.acknowledgement_received_at IS NULL
            AND NEW.acknowledgement_received_at IS NOT NULL
        )
    THEN
        RAISE EXCEPTION
            'Execution acknowledgement is immutable'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.status = 'pending_recovery' THEN
        SELECT *
        INTO reset_intent
        FROM opspilot.remediation_reset_intents
        WHERE execution_id = OLD.id;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Recovery requires a durable reset intention'
                USING ERRCODE = '55000';
        END IF;

        IF NEW.acknowledgement_received_at IS NULL
            OR NEW.acknowledgement_received_at < reset_intent.intended_at
            OR OLD.verification_result IS NOT NULL
            OR NEW.verification_result IS NOT NULL
            OR NEW.changes_state IS NOT TRUE
            OR NEW.requires_approval IS NOT TRUE
            OR NEW.approval_id IS NULL
            OR jsonb_typeof(NEW.action_results)
                IS DISTINCT FROM 'array'
            OR jsonb_typeof(NEW.plan_snapshot -> 'actions')
                IS DISTINCT FROM 'array'
        THEN
            RAISE EXCEPTION
                'Invalid recovery context'
                USING ERRCODE = '55000';
        END IF;

        IF jsonb_array_length(OLD.action_results)
                <> reset_intent.action_index
            OR jsonb_array_length(NEW.action_results)
                <> reset_intent.action_index + 1
            OR jsonb_array_length(NEW.plan_snapshot -> 'actions')
                <> reset_intent.action_index + 1
            OR NEW.plan_snapshot -> 'actions'
                -> reset_intent.action_index ->> 'action'
                IS DISTINCT FROM 'reset_demo_fault'
        THEN
            RAISE EXCEPTION
                'Recovery requires the completed reset action'
                USING ERRCODE = '55000';
        END IF;

        IF EXISTS (
            SELECT 1
            FROM jsonb_array_elements(OLD.action_results)
                WITH ORDINALITY AS previous(result, position)
            WHERE previous.result ->> 'status'
                    IS DISTINCT FROM 'succeeded'
                OR previous.result ->> 'error_code' IS NOT NULL
                OR previous.result ->> 'action'
                    IS DISTINCT FROM (
                        NEW.plan_snapshot -> 'actions'
                        -> ((previous.position - 1)::integer)
                        ->> 'action'
                    )
        ) THEN
            RAISE EXCEPTION
                'Recovery requires successful diagnostic actions'
                USING ERRCODE = '55000';
        END IF;

        reset_result := NEW.action_results
            -> reset_intent.action_index;

        before_fault := reset_result -> 'details' -> 'before';
        after_fault := reset_result -> 'details' -> 'after';

        IF reset_result ->> 'action'
                IS DISTINCT FROM 'reset_demo_fault'
            OR reset_result ->> 'status'
                IS DISTINCT FROM 'succeeded'
            OR reset_result ->> 'error_code' IS NOT NULL
            OR reset_result -> 'details' ->> 'service_name'
                IS DISTINCT FROM 'demo-api'
            OR jsonb_typeof(before_fault) IS DISTINCT FROM 'object'
            OR jsonb_typeof(after_fault) IS DISTINCT FROM 'object'
        THEN
            RAISE EXCEPTION
                'Recovery requires a successful reset acknowledgement'
                USING ERRCODE = '55000';
        END IF;

        IF before_fault ->> 'instance_id'
                IS DISTINCT FROM reset_intent.fault_instance_id::text
            OR before_fault -> 'generation'
                IS DISTINCT FROM to_jsonb(reset_intent.fault_generation)
            OR before_fault ->> 'mode'
                IS DISTINCT FROM reset_intent.fault_mode
            OR after_fault ->> 'instance_id'
                IS DISTINCT FROM reset_intent.fault_instance_id::text
            OR after_fault -> 'generation'
                IS DISTINCT FROM to_jsonb(
                    reset_intent.fault_generation::numeric + 1
                )
            OR after_fault ->> 'mode'
                IS DISTINCT FROM 'normal'
        THEN
            RAISE EXCEPTION
                'Reset acknowledgement does not match authorized fault'
                USING ERRCODE = '55000';
        END IF;

        IF (
            before_fault ->> 'changed_at'
                ~ '(Z|[+-][0-9]{2}:[0-9]{2})$'
        ) IS NOT TRUE
            OR (
                after_fault ->> 'changed_at'
                    ~ '(Z|[+-][0-9]{2}:[0-9]{2})$'
            ) IS NOT TRUE
        THEN
            RAISE EXCEPTION
                'Invalid reset acknowledgement timestamp'
                USING ERRCODE = '55000';
        END IF;

        BEGIN
            before_changed_at := (
                before_fault ->> 'changed_at'
            )::timestamptz;

            after_changed_at := (
                after_fault ->> 'changed_at'
            )::timestamptz;
        EXCEPTION
            WHEN invalid_datetime_format
                OR datetime_field_overflow
                OR invalid_text_representation
            THEN
                RAISE EXCEPTION
                    'Invalid reset acknowledgement timestamp'
                    USING ERRCODE = '55000';
        END;

        IF before_changed_at
                IS DISTINCT FROM reset_intent.fault_changed_at
            OR after_changed_at < reset_intent.evidence_evaluated_at
            OR after_changed_at < before_changed_at
            OR NOT isfinite(before_changed_at)
            OR NOT isfinite(after_changed_at)
            OR NOT isfinite(NEW.acknowledgement_received_at)
        THEN
            RAISE EXCEPTION
                'Invalid reset acknowledgement timestamp ordering'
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


def replace_constraints(old, new) -> None:
    for name in old:
        op.drop_constraint(
            op.f(name),
            TABLE,
            schema=SCHEMA,
            type_="check",
        )

    for name, expression in new.items():
        op.create_check_constraint(
            op.f(name),
            TABLE,
            expression,
            schema=SCHEMA,
        )


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column(
            "acknowledgement_received_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        schema=SCHEMA,
    )

    replace_constraints(
        OLD_CONSTRAINTS,
        NEW_CONSTRAINTS,
    )

    op.execute(NEW_LIFECYCLE_SQL)


def downgrade() -> None:
    op.execute("LOCK TABLE opspilot.remediation_executions IN ACCESS EXCLUSIVE MODE")

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM opspilot.remediation_executions
                WHERE acknowledgement_received_at IS NOT NULL
                    OR status = 'pending_recovery'
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard persisted recovery acknowledgement records'
                    USING ERRCODE = '55000';
            END IF;
        END;
        $$;
        """
    )

    op.execute(OLD_LIFECYCLE_SQL)

    replace_constraints(
        NEW_CONSTRAINTS,
        OLD_CONSTRAINTS,
    )

    op.drop_column(
        TABLE,
        "acknowledgement_received_at",
        schema=SCHEMA,
    )
