from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.models import RemediationExecution
from app.models.remediation import RemediationAttempt
from app.remediation.execution_repository import (
    ExecutionConflictError,
    ExecutionRepository,
)

FINGERPRINT = "a" * 64
OPERATOR_ID = "integration-operator"


@pytest.fixture
def attempt():
    return RemediationAttempt(
        id=uuid4(),
        investigation_id=uuid4(),
        model_name="openai/gpt-oss-20b",
        status="planned",
        plan={
            "summary": "Inspect the sandbox service",
            "actions": [
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Inspect the observed failure",
                    "evidence_ids": ["E1"],
                }
                for action in (
                    "check_service_health",
                    "inspect_service_metrics",
                )
            ],
            "limitations": [
                "Current conditions require verification",
            ],
        },
        abstention=None,
        risk_level="low",
        changes_state=False,
        requires_approval=False,
        error_code=None,
    )


@pytest.fixture
def execution(attempt):
    return RemediationExecution(
        id=uuid4(),
        remediation_attempt_id=attempt.id,
        approval_id=None,
        operator_id=OPERATOR_ID,
        review_fingerprint=FINGERPRINT,
        fingerprint_version=1,
        status="pending",
        plan_snapshot=attempt.plan,
        changes_state=False,
        requires_approval=False,
        action_results=[],
        verification_result=None,
        error_code=None,
        created_at=datetime.now(UTC),
        started_at=None,
        finished_at=None,
    )


@pytest.fixture
def session(execution):
    database_session = Mock(spec=Session)

    database_session.get.return_value = execution

    database_session.execute.return_value.scalar_one_or_none.return_value = execution.id

    return database_session


@pytest.fixture
def repository(session):
    return ExecutionRepository(session)


def make_running(execution):
    execution.status = "running"

    execution.started_at = execution.created_at + timedelta(seconds=1)


def assert_no_transaction_completion(session):
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "changes_state",
    [False, True],
)
def test_reserve_execution(
    repository,
    session,
    attempt,
    execution,
    changes_state,
):
    approval_id = None

    if changes_state:
        attempt.plan = {
            **attempt.plan,
            "actions": [
                *attempt.plan["actions"],
                {
                    "action": "reset_demo_fault",
                    "target_service": "demo-api",
                    "reason": "Recover the sandbox",
                    "evidence_ids": ["E1"],
                },
            ],
        }

        attempt.risk_level = "medium"
        attempt.changes_state = True
        attempt.requires_approval = True

        approval_id = uuid4()

    execution_id = repository.reserve(
        attempt=attempt,
        approval_id=approval_id,
        operator_id=OPERATOR_ID,
        review_fingerprint=FINGERPRINT,
    )

    assert execution_id == execution.id

    session.execute.assert_called_once()

    statement = session.execute.call_args.args[0]

    compiled = statement.compile(
        dialect=postgresql.dialect(),
    )

    sql = " ".join(str(compiled).split())

    assert "INSERT INTO opspilot.remediation_executions" in sql

    assert "ON CONFLICT (remediation_attempt_id) DO NOTHING" in sql

    assert "RETURNING opspilot.remediation_executions.id" in sql

    values = compiled.params

    assert values["remediation_attempt_id"] == attempt.id

    assert values["approval_id"] == approval_id
    assert values["operator_id"] == OPERATOR_ID
    assert values["review_fingerprint"] == FINGERPRINT
    assert values["fingerprint_version"] == 1
    assert values["status"] == "pending"

    assert values["plan_snapshot"] == attempt.plan

    assert values["plan_snapshot"] is not attempt.plan

    assert values["plan_snapshot"]["actions"] is not attempt.plan["actions"]

    assert values["changes_state"] is changes_state

    assert values["requires_approval"] is changes_state

    assert values["action_results"] == []

    assert_no_transaction_completion(session)


def test_reserve_rejects_duplicate_execution(
    repository,
    session,
    attempt,
):
    session.execute.return_value.scalar_one_or_none.return_value = None

    with pytest.raises(
        ExecutionConflictError,
        match="Remediation attempt already has an execution",
    ):
        repository.reserve(
            attempt=attempt,
            approval_id=None,
            operator_id=OPERATOR_ID,
            review_fingerprint=FINGERPRINT,
        )

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "outcome",
    [
        "failed",
        "abstained",
        "missing_plan",
        "missing_approval",
        "unexpected_approval",
    ],
)
def test_reserve_rejects_invalid_reservation(
    repository,
    session,
    attempt,
    outcome,
):
    approval_id = None

    if outcome in ("failed", "abstained"):
        attempt.status = outcome

    elif outcome == "missing_plan":
        attempt.plan = None

    elif outcome == "missing_approval":
        attempt.changes_state = True
        attempt.requires_approval = True

    else:
        approval_id = uuid4()

    with pytest.raises(ValueError):
        repository.reserve(
            attempt=attempt,
            approval_id=approval_id,
            operator_id=OPERATOR_ID,
            review_fingerprint=FINGERPRINT,
        )

    session.execute.assert_not_called()

    assert_no_transaction_completion(session)


def test_claim_pending_execution(
    repository,
    session,
    execution,
):
    started_at = execution.created_at + timedelta(seconds=1)

    claimed = repository.claim(
        execution.id,
        started_at=started_at,
    )

    assert claimed is execution
    assert execution.status == "running"
    assert execution.started_at == started_at

    assert execution.finished_at is None

    session.get.assert_called_once_with(
        RemediationExecution,
        execution.id,
        with_for_update=True,
        populate_existing=True,
    )

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "status",
    [
        "running",
        "succeeded",
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_claim_rejects_nonpending_execution(
    repository,
    session,
    execution,
    status,
):
    execution.status = status

    with pytest.raises(ExecutionConflictError):
        repository.claim(
            execution.id,
            started_at=(execution.created_at + timedelta(seconds=1)),
        )

    assert execution.status == status

    assert_no_transaction_completion(session)


def test_claim_rejects_missing_execution(
    repository,
    session,
):
    session.get.return_value = None

    with pytest.raises(
        LookupError,
        match="Execution not found",
    ):
        repository.claim(
            uuid4(),
            started_at=datetime.now(UTC),
        )

    assert_no_transaction_completion(session)


def test_record_action_results_in_plan_order(
    repository,
    session,
    execution,
):
    make_running(execution)

    first_result = {
        "action": "check_service_health",
        "status": "succeeded",
        "details": {
            "reachable": True,
        },
    }

    second_result = {
        "action": "inspect_service_metrics",
        "status": "succeeded",
        "details": {
            "error_rate_percent": 100.0,
        },
    }

    original_results = execution.action_results

    repository.record_action_result(
        execution.id,
        action_index=0,
        result=first_result,
    )

    assert execution.action_results == [
        first_result,
    ]

    assert execution.action_results is not original_results

    assert execution.action_results[0] is not first_result

    assert execution.action_results[0]["details"] is not first_result["details"]

    repository.record_action_result(
        execution.id,
        action_index=1,
        result=second_result,
    )

    assert execution.action_results == [
        first_result,
        second_result,
    ]

    assert execution.status == "running"

    assert session.get.call_count == 2

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "succeeded",
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_record_action_rejects_nonrunning_execution(
    repository,
    session,
    execution,
    status,
):
    execution.status = status

    with pytest.raises(ExecutionConflictError):
        repository.record_action_result(
            execution.id,
            action_index=0,
            result={
                "action": "check_service_health",
                "status": "succeeded",
            },
        )

    assert execution.action_results == []

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "action_index",
    [-1, 1, 2],
)
def test_record_action_rejects_unexpected_index(
    repository,
    session,
    execution,
    action_index,
):
    make_running(execution)

    with pytest.raises(ExecutionConflictError):
        repository.record_action_result(
            execution.id,
            action_index=action_index,
            result={
                "action": "check_service_health",
                "status": "succeeded",
            },
        )

    assert execution.action_results == []

    assert_no_transaction_completion(session)


def test_record_action_rejects_duplicate_result(
    repository,
    session,
    execution,
):
    make_running(execution)

    result = {
        "action": "check_service_health",
        "status": "succeeded",
    }

    repository.record_action_result(
        execution.id,
        action_index=0,
        result=result,
    )

    with pytest.raises(ExecutionConflictError):
        repository.record_action_result(
            execution.id,
            action_index=0,
            result=result,
        )

    assert execution.action_results == [result]

    assert_no_transaction_completion(session)


def test_record_action_rejects_unplanned_action(
    repository,
    session,
    execution,
):
    make_running(execution)

    with pytest.raises(ValueError):
        repository.record_action_result(
            execution.id,
            action_index=0,
            result={
                "action": "reset_demo_fault",
                "status": "succeeded",
            },
        )

    assert execution.action_results == []

    assert_no_transaction_completion(session)


def test_record_action_rejects_exhausted_plan(
    repository,
    session,
    execution,
):
    make_running(execution)

    execution.action_results = [
        {
            "action": action["action"],
            "status": "succeeded",
        }
        for action in execution.plan_snapshot["actions"]
    ]

    with pytest.raises(ExecutionConflictError):
        repository.record_action_result(
            execution.id,
            action_index=2,
            result={
                "action": "reset_demo_fault",
                "status": "succeeded",
            },
        )

    assert len(execution.action_results) == 2

    assert_no_transaction_completion(session)


def test_finish_successful_execution(
    repository,
    session,
    execution,
):
    make_running(execution)

    execution.action_results = [
        {
            "action": action["action"],
            "status": "succeeded",
        }
        for action in execution.plan_snapshot["actions"]
    ]

    verification = {
        "status": "verified",
    }

    finished_at = execution.started_at + timedelta(seconds=1)

    repository.finish(
        execution.id,
        status="succeeded",
        finished_at=finished_at,
        verification_result=verification,
    )

    assert execution.status == "succeeded"
    assert execution.finished_at == finished_at

    assert execution.verification_result == verification

    assert execution.verification_result is not verification

    assert execution.error_code is None

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "status",
    [
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_finish_unsuccessful_execution(
    repository,
    session,
    execution,
    status,
):
    make_running(execution)

    finished_at = execution.started_at + timedelta(seconds=1)

    repository.finish(
        execution.id,
        status=status,
        finished_at=finished_at,
        error_code="synthetic_execution_error",
    )

    assert execution.status == status
    assert execution.finished_at == finished_at

    assert execution.error_code == "synthetic_execution_error"

    assert execution.verification_result is None

    assert_no_transaction_completion(session)


def test_block_pending_execution(
    repository,
    session,
    execution,
):
    finished_at = execution.created_at + timedelta(seconds=1)

    repository.finish(
        execution.id,
        status="blocked",
        finished_at=finished_at,
        error_code="safety_gate_blocked",
    )

    assert execution.status == "blocked"
    assert execution.started_at is None
    assert execution.finished_at == finished_at
    assert execution.action_results == []

    assert_no_transaction_completion(session)


def test_finish_rejects_incomplete_success(
    repository,
    session,
    execution,
):
    make_running(execution)

    with pytest.raises(ValueError):
        repository.finish(
            execution.id,
            status="succeeded",
            finished_at=(execution.started_at + timedelta(seconds=1)),
        )

    assert execution.status == "running"
    assert execution.finished_at is None

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "status",
    [
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_finish_requires_error_code(
    repository,
    session,
    execution,
    status,
):
    make_running(execution)

    with pytest.raises(ValueError):
        repository.finish(
            execution.id,
            status=status,
            finished_at=(execution.started_at + timedelta(seconds=1)),
        )

    assert execution.status == "running"
    assert execution.finished_at is None

    assert_no_transaction_completion(session)


def test_finish_rejects_terminal_execution(
    repository,
    session,
    execution,
):
    execution.status = "succeeded"

    with pytest.raises(ExecutionConflictError):
        repository.finish(
            execution.id,
            status="failed",
            finished_at=datetime.now(UTC),
            error_code="unexpected_failure",
        )

    assert execution.status == "succeeded"

    assert_no_transaction_completion(session)


def test_finish_rejects_nonterminal_destination(
    repository,
    session,
    execution,
):
    with pytest.raises(ValueError):
        repository.finish(
            execution.id,
            status="running",
            finished_at=datetime.now(UTC),
        )

    assert execution.status == "pending"

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "outcome",
    [
        "invalid_operator",
        "invalid_fingerprint",
        "invalid_policy",
        "missing_policy",
        "invalid_plan",
    ],
)
def test_reserve_rejects_invalid_execution_metadata(
    repository,
    session,
    attempt,
    outcome,
):
    operator_id = OPERATOR_ID
    fingerprint = FINGERPRINT

    if outcome == "invalid_operator":
        operator_id = "   "

    elif outcome == "invalid_fingerprint":
        fingerprint = "invalid"

    elif outcome == "invalid_policy":
        attempt.changes_state = True
        attempt.requires_approval = False

    elif outcome == "missing_policy":
        attempt.requires_approval = None

    else:
        attempt.plan = {}

    with pytest.raises(ValueError):
        repository.reserve(
            attempt=attempt,
            approval_id=None,
            operator_id=operator_id,
            review_fingerprint=fingerprint,
        )

    session.execute.assert_not_called()

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    ("action_index", "result", "expected_error"),
    [
        (
            False,
            {
                "action": "check_service_health",
                "status": "succeeded",
            },
            ExecutionConflictError,
        ),
        (
            0,
            [],
            ValueError,
        ),
        (
            0,
            {
                "action": "check_service_health",
                "status": "unknown",
            },
            ValueError,
        ),
    ],
)
def test_record_action_rejects_invalid_result_structure(
    repository,
    session,
    execution,
    action_index,
    result,
    expected_error,
):
    make_running(execution)

    with pytest.raises(expected_error):
        repository.record_action_result(
            execution.id,
            action_index=action_index,
            result=result,
        )

    assert execution.action_results == []

    session.flush.assert_not_called()

    assert_no_transaction_completion(session)


def test_record_action_rejects_progress_after_failure(
    repository,
    session,
    execution,
):
    make_running(execution)

    first_result = {
        "action": "check_service_health",
        "status": "failed",
    }

    repository.record_action_result(
        execution.id,
        action_index=0,
        result=first_result,
    )

    with pytest.raises(
        ExecutionConflictError,
        match="Previous execution action did not succeed",
    ):
        repository.record_action_result(
            execution.id,
            action_index=1,
            result={
                "action": "inspect_service_metrics",
                "status": "succeeded",
            },
        )

    assert execution.action_results == [
        first_result,
    ]

    session.flush.assert_called_once()

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "outcome",
    [
        "success_with_error",
        "unsuccessful_action",
        "blank_error",
        "pending_failed",
        "pending_verification",
        "invalid_verification",
        "unverified_state_change",
    ],
)
def test_finish_rejects_invalid_finalization(
    repository,
    session,
    execution,
    outcome,
):
    make_running(execution)

    execution.action_results = [
        {
            "action": action["action"],
            "status": "succeeded",
        }
        for action in execution.plan_snapshot["actions"]
    ]

    status = "succeeded"
    error_code = None

    verification = {
        "status": "verified",
    }

    expected_error = ValueError

    if outcome == "success_with_error":
        error_code = "unexpected_error"

    elif outcome == "unsuccessful_action":
        execution.action_results[-1]["status"] = "failed"

    elif outcome == "blank_error":
        status = "failed"
        error_code = "   "

    elif outcome == "pending_failed":
        execution.status = "pending"
        execution.started_at = None
        execution.action_results = []
        status = "failed"
        error_code = "execution_error"
        expected_error = ExecutionConflictError

    elif outcome == "pending_verification":
        execution.status = "pending"
        execution.started_at = None
        execution.action_results = []
        status = "blocked"
        error_code = "safety_gate_blocked"

    elif outcome == "invalid_verification":
        verification = []

    else:
        execution.changes_state = True
        execution.requires_approval = True
        execution.approval_id = uuid4()

        execution.plan_snapshot = {
            **execution.plan_snapshot,
            "actions": [
                *execution.plan_snapshot["actions"],
                {
                    "action": "reset_demo_fault",
                    "target_service": "demo-api",
                    "reason": "Recover the sandbox",
                    "evidence_ids": ["E1"],
                },
            ],
        }

        execution.action_results = [
            *execution.action_results,
            {
                "action": "reset_demo_fault",
                "status": "succeeded",
            },
        ]

        verification = None

    original_status = execution.status

    with pytest.raises(expected_error):
        repository.finish(
            execution.id,
            status=status,
            finished_at=(execution.created_at + timedelta(seconds=5)),
            error_code=error_code,
            verification_result=verification,
        )

    assert execution.status == original_status
    assert execution.finished_at is None
    assert execution.error_code is None

    session.flush.assert_not_called()

    assert_no_transaction_completion(session)
