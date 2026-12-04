from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.execution_repository import ExecutionConflictError
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import FaultState
from app.remediation.reset_evidence import ResetEvidence
from app.remediation.reset_intent_repository import ResetIntentRepository

NOW = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)

FINGERPRINT = "a" * 64


@pytest.fixture
def evidence():
    fault = FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="dependency_failure",
        changed_at=NOW - timedelta(minutes=2),
    )

    return ResetEvidence(
        fault=fault,
        evaluation_time=NOW - timedelta(seconds=2),
        scraped_at=NOW - timedelta(seconds=5),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=100.0,
        p95_latency_seconds=0.25,
    )


@pytest.fixture
def execution():
    actions = [
        {
            "action": action,
            "target_service": "demo-api",
            "reason": "Inspect and recover the sandbox",
            "evidence_ids": ["E1"],
        }
        for action in (
            "check_service_health",
            "inspect_service_metrics",
            "reset_demo_fault",
        )
    ]

    return RemediationExecution(
        id=uuid4(),
        remediation_attempt_id=uuid4(),
        approval_id=uuid4(),
        operator_id="sandbox-operator",
        review_fingerprint=FINGERPRINT,
        fingerprint_version=1,
        status="running",
        plan_snapshot={
            "summary": "Recover the sandbox",
            "actions": actions,
            "limitations": [
                "Controlled recovery only",
            ],
        },
        changes_state=True,
        requires_approval=True,
        action_results=[
            {
                "action": "check_service_health",
                "status": "succeeded",
                "details": {
                    "service_name": "demo-api",
                    "health_endpoint_ok": True,
                },
            },
            {
                "action": "inspect_service_metrics",
                "status": "succeeded",
                "details": {
                    "service_name": "demo-api",
                    "collection_status": "available",
                },
            },
        ],
        verification_result=None,
        error_code=None,
        created_at=NOW - timedelta(seconds=25),
        started_at=NOW - timedelta(seconds=20),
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
    return ResetIntentRepository(session)


def assert_no_transaction_completion(session):
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_reset_intent_model_has_expected_columns():
    table = RemediationResetIntent.__table__

    assert table.name == "remediation_reset_intents"
    assert table.schema == "opspilot"

    assert set(table.columns.keys()) == {
        "execution_id",
        "action_index",
        "fault_instance_id",
        "fault_generation",
        "fault_mode",
        "fault_changed_at",
        "evidence_evaluated_at",
        "scraped_at",
        "evidence_snapshot",
        "intended_at",
    }

    assert all(not column.nullable for column in table.columns)

    assert list(table.primary_key.columns.keys()) == ["execution_id"]

    foreign_keys = list(table.c.execution_id.foreign_keys)

    assert len(foreign_keys) == 1

    assert foreign_keys[0].target_fullname == ("opspilot.remediation_executions.id")

    assert foreign_keys[0].ondelete == "RESTRICT"


def test_reset_intent_model_has_episode_uniqueness():
    table = RemediationResetIntent.__table__

    unique_constraints = {
        tuple(constraint.columns.keys())
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert (
        "fault_instance_id",
        "fault_generation",
    ) in unique_constraints

    checks = [
        str(constraint.name)
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    for suffix in (
        "valid_fault_generation",
        "valid_fault_mode",
        "valid_action_index",
        "valid_evidence_object",
        "valid_evidence_timestamps",
    ):
        assert any(name.endswith(suffix) for name in checks)


def test_record_reset_intent(
    repository,
    session,
    execution,
    evidence,
):
    execution_id = repository.record_intent(
        execution.id,
        evidence=evidence,
        intended_at=NOW,
    )

    assert execution_id == execution.id

    session.get.assert_called_once_with(
        RemediationExecution,
        execution.id,
        with_for_update=True,
        populate_existing=True,
    )

    session.execute.assert_called_once()

    statement = session.execute.call_args.args[0]

    compiled = statement.compile(
        dialect=postgresql.dialect(),
    )

    sql = " ".join(str(compiled).split())

    assert "INSERT INTO opspilot.remediation_reset_intents" in sql

    assert "ON CONFLICT DO NOTHING" in sql

    assert "RETURNING opspilot.remediation_reset_intents.execution_id" in sql

    values = compiled.params

    assert values["execution_id"] == execution.id
    assert values["action_index"] == 2

    assert values["fault_instance_id"] == (evidence.fault.instance_id)

    assert values["fault_generation"] == (evidence.fault.generation)

    assert values["fault_mode"] == evidence.fault.mode

    assert values["fault_changed_at"] == (evidence.fault.changed_at)

    assert values["evidence_evaluated_at"] == (evidence.evaluation_time)

    assert values["scraped_at"] == evidence.scraped_at
    assert values["intended_at"] == NOW

    assert values["evidence_snapshot"] == {
        "target_instance": evidence.target_instance,
        "minimum_sample_count": evidence.minimum_sample_count,
        "availability": evidence.availability,
        "request_rate": evidence.request_rate,
        "error_rate_percent": evidence.error_rate_percent,
        "p95_latency_seconds": evidence.p95_latency_seconds,
    }

    assert execution.status == "running"
    assert len(execution.action_results) == 2

    assert_no_transaction_completion(session)


def test_record_reset_intent_rejects_duplicate_reservation(
    repository,
    session,
    execution,
    evidence,
):
    session.execute.return_value.scalar_one_or_none.return_value = None

    with pytest.raises(
        ExecutionConflictError,
        match="Reset intention already reserved",
    ):
        repository.record_intent(
            execution.id,
            evidence=evidence,
            intended_at=NOW,
        )

    assert_no_transaction_completion(session)


def test_record_reset_intent_rejects_missing_execution(
    repository,
    session,
    evidence,
):
    session.get.return_value = None

    with pytest.raises(
        LookupError,
        match="Execution not found",
    ):
        repository.record_intent(
            uuid4(),
            evidence=evidence,
            intended_at=NOW,
        )

    session.execute.assert_not_called()

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "scenario",
    [
        "pending_execution",
        "terminal_execution",
        "read_only_execution",
        "missing_approval_requirement",
        "missing_approval",
        "missing_start_timestamp",
        "missing_reset_action",
        "incomplete_diagnostics",
        "failed_diagnostic",
        "incorrect_diagnostic_order",
    ],
)
def test_record_reset_intent_rejects_ineligible_execution(
    repository,
    session,
    execution,
    evidence,
    scenario,
):
    if scenario == "pending_execution":
        execution.status = "pending"

    elif scenario == "terminal_execution":
        execution.status = "succeeded"

    elif scenario == "read_only_execution":
        execution.changes_state = False

    elif scenario == "missing_approval_requirement":
        execution.requires_approval = False

    elif scenario == "missing_approval":
        execution.approval_id = None

    elif scenario == "missing_start_timestamp":
        execution.started_at = None

    elif scenario == "missing_reset_action":
        execution.plan_snapshot["actions"].pop()

    elif scenario == "incomplete_diagnostics":
        execution.action_results.pop()

    elif scenario == "failed_diagnostic":
        execution.action_results[1]["status"] = "failed"

    else:
        execution.action_results.reverse()

    with pytest.raises(ExecutionSafetyError) as captured:
        repository.record_intent(
            execution.id,
            evidence=evidence,
            intended_at=NOW,
        )

    assert captured.value.code == ("execution_not_ready_for_reset")

    session.execute.assert_not_called()

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        (
            "expired_evidence",
            "reset_evidence_expired",
        ),
        (
            "normal_fault",
            "invalid_reset_intent_evidence",
        ),
        (
            "insufficient_traffic",
            "invalid_reset_intent_evidence",
        ),
        (
            "unconfirmed_failure",
            "invalid_reset_intent_evidence",
        ),
        (
            "insufficient_samples",
            "invalid_reset_intent_evidence",
        ),
        (
            "evidence_before_claim",
            "invalid_reset_intent_evidence",
        ),
        (
            "future_scrape",
            "invalid_reset_intent_evidence",
        ),
        (
            "nonfinite_measurement",
            "invalid_reset_intent_evidence",
        ),
        (
            "invalid_generation",
            "invalid_reset_intent_evidence",
        ),
    ],
)
def test_record_reset_intent_rejects_invalid_evidence(
    repository,
    session,
    execution,
    evidence,
    scenario,
    error_code,
):
    if scenario == "expired_evidence":
        evidence = replace(
            evidence,
            scraped_at=NOW - timedelta(seconds=16),
        )

    elif scenario == "normal_fault":
        evidence = replace(
            evidence,
            fault=evidence.fault.model_copy(
                update={"mode": "normal"},
            ),
        )

    elif scenario == "insufficient_traffic":
        evidence = replace(
            evidence,
            request_rate=0.19,
        )

    elif scenario == "unconfirmed_failure":
        evidence = replace(
            evidence,
            error_rate_percent=0.0,
        )

    elif scenario == "insufficient_samples":
        evidence = replace(
            evidence,
            minimum_sample_count=7,
        )

    elif scenario == "evidence_before_claim":
        evidence = replace(
            evidence,
            evaluation_time=(execution.started_at - timedelta(seconds=1)),
            scraped_at=(execution.started_at - timedelta(seconds=2)),
        )

    elif scenario == "future_scrape":
        evidence = replace(
            evidence,
            scraped_at=NOW + timedelta(seconds=1),
        )

    elif scenario == "nonfinite_measurement":
        evidence = replace(
            evidence,
            p95_latency_seconds=float("nan"),
        )

    else:
        evidence = replace(
            evidence,
            fault=evidence.fault.model_copy(
                update={"generation": True},
            ),
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        repository.record_intent(
            execution.id,
            evidence=evidence,
            intended_at=NOW,
        )

    assert captured.value.code == error_code

    session.execute.assert_not_called()

    assert_no_transaction_completion(session)


def test_record_reset_intent_accepts_latency_fault(
    repository,
    session,
    execution,
    evidence,
):
    evidence = replace(
        evidence,
        fault=evidence.fault.model_copy(
            update={"mode": "high_latency"},
        ),
        error_rate_percent=0.0,
        p95_latency_seconds=0.5,
    )

    result = repository.record_intent(
        execution.id,
        evidence=evidence,
        intended_at=NOW,
    )

    assert result == execution.id

    session.execute.assert_called_once()

    assert_no_transaction_completion(session)


def test_record_reset_intent_accepts_optional_logs_action(
    repository,
    session,
    execution,
    evidence,
):
    execution.plan_snapshot["actions"].insert(
        2,
        {
            "action": "inspect_service_logs",
            "target_service": "demo-api",
            "reason": "Inspect operational logs",
            "evidence_ids": ["E1"],
        },
    )

    execution.action_results.append(
        {
            "action": "inspect_service_logs",
            "status": "succeeded",
        }
    )

    result = repository.record_intent(
        execution.id,
        evidence=evidence,
        intended_at=NOW,
    )

    assert result == execution.id

    statement = session.execute.call_args.args[0]

    compiled = statement.compile(
        dialect=postgresql.dialect(),
    )

    assert compiled.params["action_index"] == 3

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_plan",
        "unsafe_action_order",
        "unhealthy_endpoint",
        "missing_health_details",
        "incomplete_metrics",
        "missing_metrics_details",
    ],
)
def test_reset_intent_rejects_unsafe_diagnostics(
    repository,
    session,
    execution,
    evidence,
    scenario,
):
    if scenario == "invalid_plan":
        execution.plan_snapshot = {}

    elif scenario == "unsafe_action_order":
        actions = execution.plan_snapshot["actions"]

        execution.plan_snapshot["actions"] = [
            actions[2],
            actions[0],
            actions[1],
        ]

    elif scenario == "unhealthy_endpoint":
        execution.action_results[0]["details"]["health_endpoint_ok"] = False

    elif scenario == "missing_health_details":
        execution.action_results[0].pop("details")

    elif scenario == "incomplete_metrics":
        execution.action_results[1]["details"]["collection_status"] = "partial"

    else:
        execution.action_results[1].pop("details")

    with pytest.raises(ExecutionSafetyError) as captured:
        repository.record_intent(
            execution.id,
            evidence=evidence,
            intended_at=NOW,
        )

    assert captured.value.code == ("execution_not_ready_for_reset")

    session.execute.assert_not_called()

    assert_no_transaction_completion(session)


@pytest.mark.parametrize(
    "scenario",
    [
        "naive_evaluation",
        "naive_scrape",
        "future_evaluation",
        "recent_fault",
        "zero_generation",
        "negative_latency",
        "infinite_request_rate",
        "invalid_target",
        "fractional_sample_count",
        "unavailable_target",
        "naive_intention_timestamp",
    ],
)
def test_reset_intent_rejects_inconsistent_evidence(
    repository,
    session,
    execution,
    evidence,
    scenario,
):
    intended_at = NOW

    if scenario == "naive_evaluation":
        evidence = replace(
            evidence,
            evaluation_time=(
                evidence.evaluation_time.replace(
                    tzinfo=None,
                )
            ),
        )

    elif scenario == "naive_scrape":
        evidence = replace(
            evidence,
            scraped_at=evidence.scraped_at.replace(
                tzinfo=None,
            ),
        )

    elif scenario == "future_evaluation":
        evidence = replace(
            evidence,
            evaluation_time=NOW + timedelta(seconds=1),
        )

    elif scenario == "recent_fault":
        evidence = replace(
            evidence,
            fault=evidence.fault.model_copy(
                update={
                    "changed_at": (NOW - timedelta(seconds=30)),
                },
            ),
        )

    elif scenario == "zero_generation":
        evidence = replace(
            evidence,
            fault=evidence.fault.model_copy(
                update={"generation": 0},
            ),
        )

    elif scenario == "negative_latency":
        evidence = replace(
            evidence,
            p95_latency_seconds=-0.5,
        )

    elif scenario == "infinite_request_rate":
        evidence = replace(
            evidence,
            request_rate=float("inf"),
        )

    elif scenario == "invalid_target":
        evidence = replace(
            evidence,
            target_instance="   ",
        )

    elif scenario == "fractional_sample_count":
        evidence = replace(
            evidence,
            minimum_sample_count=8.5,
        )

    elif scenario == "unavailable_target":
        evidence = replace(
            evidence,
            availability=0.0,
        )

    else:
        intended_at = NOW.replace(tzinfo=None)

    with pytest.raises(ExecutionSafetyError) as captured:
        repository.record_intent(
            execution.id,
            evidence=evidence,
            intended_at=intended_at,
        )

    assert captured.value.code == ("invalid_reset_intent_evidence")

    session.execute.assert_not_called()

    assert_no_transaction_completion(session)
