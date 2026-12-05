from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    Incident,
    Investigation,
    RemediationApproval,
    RemediationAttempt,
)
from app.remediation import execution_service
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_repository import (
    ExecutionConflictError,
    ExecutionRepository,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.execution_schemas import ExecutionRequest
from app.remediation.execution_service import ExecutionService
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
    FaultStateError,
)
from app.remediation.integrity import compute_review_fingerprint
from app.remediation.reset_evidence import ResetEvidence
from app.remediation.reset_intent_repository import ResetIntentRepository

NOW = datetime(2026, 12, 4, 7, 30, tzinfo=UTC)

OBSERVED_AT = NOW - timedelta(minutes=2)

OPERATOR_ID = "sandbox-operator"

DIAGNOSTIC_ACTIONS = (
    "check_service_health",
    "inspect_service_metrics",
)


@pytest.fixture
def execution_inputs():
    incident = Incident(
        id=uuid4(),
        title="Sandbox operational failure",
        description="Elevated order-request errors",
        service_name="demo-api",
        severity="critical",
        status="open",
        incident_kind="elevated_error_rate",
        first_observed_at=OBSERVED_AT,
        last_observed_at=OBSERVED_AT,
    )

    investigation = Investigation(
        id=uuid4(),
        incident_id=incident.id,
        model_name="openai/gpt-oss-20b",
        status="completed",
        incident_context={
            "incident_id": str(incident.id),
            "service_name": incident.service_name,
            "incident_kind": incident.incident_kind,
            "severity": incident.severity,
            "title": incident.title,
            "first_observed_at": OBSERVED_AT.isoformat(),
            "last_observed_at": OBSERVED_AT.isoformat(),
        },
        report={
            "status": "completed",
            "summary": "Elevated workload errors",
            "hypotheses": [
                {
                    "statement": "Dependency failure is possible",
                    "confidence": "high",
                    "evidence_ids": ["E1"],
                }
            ],
            "recommended_actions": [
                "Inspect current workload conditions",
            ],
            "limitations": [
                "Root cause requires independent verification",
            ],
        },
        evidence=[
            {
                "evidence_id": "E1",
                "source": "prometheus",
                "observed_at": OBSERVED_AT.isoformat(),
                "summary": "error_rate_percent=100%",
            }
        ],
        tool_calls_used=1,
        created_at=OBSERVED_AT + timedelta(seconds=5),
    )

    attempt = RemediationAttempt(
        id=uuid4(),
        investigation_id=investigation.id,
        model_name="openai/gpt-oss-20b",
        status="planned",
        plan={
            "summary": "Inspect the affected service",
            "actions": [
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Collect current operational evidence",
                    "evidence_ids": ["E1"],
                }
                for action in DIAGNOSTIC_ACTIONS
            ],
            "limitations": [
                "Diagnostic execution only",
            ],
        },
        risk_level="low",
        changes_state=False,
        requires_approval=False,
        created_at=OBSERVED_AT + timedelta(seconds=10),
    )

    fingerprint = compute_review_fingerprint(
        attempt=attempt,
        investigation=investigation,
    )

    return SimpleNamespace(
        incident=incident,
        investigation=investigation,
        attempt=attempt,
        approval=None,
        request=ExecutionRequest(
            review_fingerprint=fingerprint,
        ),
        execution_id=uuid4(),
    )


def make_action_result(
    action,
    status="succeeded",
):
    result = {
        "action": action,
        "status": status,
        "details": {
            "service_name": "demo-api",
        },
    }

    if status != "succeeded":
        result["error_code"] = "synthetic_action_error"

    return result


@pytest.fixture
def harness(
    monkeypatch,
    execution_inputs,
):
    inputs = execution_inputs

    repository = Mock(spec=ExecutionRepository)
    repository.reserve.return_value = inputs.execution_id

    repository_constructor = Mock(
        return_value=repository,
    )

    monkeypatch.setattr(
        execution_service,
        "ExecutionRepository",
        repository_constructor,
    )

    intent_repository = Mock(spec=ResetIntentRepository)
    intent_repository.record_intent.return_value = inputs.execution_id

    intent_repository_constructor = Mock(
        return_value=intent_repository,
    )

    monkeypatch.setattr(
        execution_service,
        "ResetIntentRepository",
        intent_repository_constructor,
        raising=False,
    )

    sessions = []
    commit_failures = set()
    authorization_overrides = {}
    authorization_lock_hook = Mock()
    authorization_commit_hook = Mock()
    dispatch_overrides = {}
    dispatch_lock_hook = Mock()

    def create_session():
        session = Mock(spec=Session)

        session_index = len(sessions)

        def get_record(model, identity, **kwargs):
            records = {
                RemediationAttempt: inputs.attempt,
                Investigation: inputs.investigation,
                Incident: inputs.incident,
            }

            if session_index == 3:
                records.update(authorization_overrides)

            elif session_index == 4:
                records.update(dispatch_overrides)

            record = records.get(model)

            if record is None or record.id != identity:
                return None

            return record

        def get_approval(*args, **kwargs):
            if session_index == 3:
                authorization_lock_hook()

                return authorization_overrides.get(
                    RemediationApproval,
                    inputs.approval,
                )

            if session_index == 4:
                dispatch_lock_hook()

                return dispatch_overrides.get(
                    RemediationApproval,
                    inputs.approval,
                )

            return inputs.approval

        def commit():
            if session_index in commit_failures:
                raise SQLAlchemyError("Sensitive database failure")

            if session_index == 3 and session.scalar.called:
                authorization_commit_hook()

        session.get.side_effect = get_record
        session.scalar.side_effect = get_approval
        session.commit.side_effect = commit

        sessions.append(session)

        return session

    factory = Mock(side_effect=create_session)

    dispatcher = Mock(spec=ActionDispatcher)

    def execute_action(action, *, evaluation_time):
        assert evaluation_time == NOW

        for session in sessions:
            session.commit.assert_called_once()
            session.close.assert_called_once()

        return make_action_result(action.action)

    dispatcher.execute.side_effect = execute_action

    clock = Mock(return_value=NOW)

    service = ExecutionService(
        session_factory=factory,
        dispatcher=dispatcher,
        clock=clock,
    )

    return SimpleNamespace(
        service=service,
        inputs=inputs,
        repository=repository,
        repository_constructor=repository_constructor,
        dispatcher=dispatcher,
        factory=factory,
        sessions=sessions,
        commit_failures=commit_failures,
        clock=clock,
        authorization_overrides=authorization_overrides,
        authorization_lock_hook=authorization_lock_hook,
        authorization_commit_hook=authorization_commit_hook,
        dispatch_overrides=dispatch_overrides,
        dispatch_lock_hook=dispatch_lock_hook,
        intent_repository=intent_repository,
        intent_repository_constructor=intent_repository_constructor,
    )


def run_execution(harness):
    return harness.service.run(
        attempt_id=harness.inputs.attempt.id,
        request=harness.inputs.request,
        operator_id=OPERATOR_ID,
    )


def test_execution_service_runs_diagnostics_in_plan_order(
    harness,
):
    execution_id = run_execution(harness)

    assert execution_id == harness.inputs.execution_id

    harness.repository.reserve.assert_called_once_with(
        attempt=harness.inputs.attempt,
        approval_id=None,
        operator_id=OPERATOR_ID,
        review_fingerprint=(harness.inputs.request.review_fingerprint),
    )

    harness.repository.claim.assert_called_once_with(
        execution_id,
        started_at=NOW,
    )

    assert harness.dispatcher.execute.call_count == 2

    assert [
        invocation.args[0].action
        for invocation in (harness.dispatcher.execute.call_args_list)
    ] == list(DIAGNOSTIC_ACTIONS)

    assert harness.repository.record_action_result.call_args_list == [
        call(
            execution_id,
            action_index=index,
            result=make_action_result(action),
        )
        for index, action in enumerate(DIAGNOSTIC_ACTIONS)
    ]

    harness.repository.finish.assert_called_once_with(
        execution_id,
        status="succeeded",
        finished_at=NOW,
        error_code=None,
        verification_result=None,
    )

    assert len(harness.sessions) == 4

    assert harness.repository_constructor.call_count == 4

    for session in harness.sessions:
        session.commit.assert_called_once()
        session.close.assert_called_once()
        session.rollback.assert_not_called()

    harness.intent_repository_constructor.assert_not_called()
    harness.intent_repository.record_intent.assert_not_called()


def test_execution_service_locks_reviewed_records(
    harness,
):
    run_execution(harness)

    inputs = harness.inputs

    session = harness.sessions[0]

    assert session.get.call_args_list == [
        call(
            RemediationAttempt,
            inputs.attempt.id,
            with_for_update=True,
            populate_existing=True,
        ),
        call(
            Investigation,
            inputs.investigation.id,
            with_for_update=True,
            populate_existing=True,
        ),
        call(
            Incident,
            inputs.incident.id,
            with_for_update=True,
            populate_existing=True,
        ),
    ]

    session.scalar.assert_called_once()


@pytest.mark.parametrize(
    "missing_record",
    [
        "attempt",
        "investigation",
        "incident",
    ],
)
def test_execution_service_rejects_missing_records(
    harness,
    missing_record,
):
    attempt_id = harness.inputs.attempt.id

    setattr(
        harness.inputs,
        missing_record,
        None,
    )

    with pytest.raises(LookupError):
        harness.service.run(
            attempt_id=attempt_id,
            request=harness.inputs.request,
            operator_id=OPERATOR_ID,
        )

    harness.repository.reserve.assert_not_called()
    harness.repository.claim.assert_not_called()
    harness.dispatcher.execute.assert_not_called()

    harness.sessions[0].commit.assert_not_called()
    harness.sessions[0].rollback.assert_called_once()
    harness.sessions[0].close.assert_called_once()


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        (
            "resolved_incident",
            "incident_not_active",
        ),
        (
            "modified_plan",
            "review_fingerprint_mismatch",
        ),
        (
            "invalid_fingerprint",
            "review_fingerprint_mismatch",
        ),
    ],
)
def test_execution_service_enforces_eligibility(
    harness,
    scenario,
    error_code,
):
    inputs = harness.inputs

    if scenario == "resolved_incident":
        inputs.incident.status = "resolved"

    elif scenario == "modified_plan":
        inputs.attempt.plan["summary"] = "Modified operational proposal"

    else:
        inputs.request = ExecutionRequest(
            review_fingerprint="b" * 64,
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        run_execution(harness)

    assert captured.value.code == error_code

    harness.repository.reserve.assert_not_called()
    harness.repository.claim.assert_not_called()
    harness.dispatcher.execute.assert_not_called()

    harness.sessions[0].commit.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("matching", "fault_state_changed"),
        ("generation", "reset_evidence_fault_mismatch"),
        ("instance", "reset_evidence_fault_mismatch"),
        ("mode", "reset_evidence_fault_mismatch"),
        ("changed_at", "reset_evidence_fault_mismatch"),
        ("missing_evidence", "invalid_reset_evidence"),
        ("freshness_boundary", "fault_state_changed"),
        ("expired_after_collection", "reset_evidence_expired"),
        ("future_evaluation", "invalid_evidence_timestamp"),
        ("missing_attempt", "authorization_record_missing"),
        ("missing_investigation", "authorization_record_missing"),
        ("missing_incident", "authorization_record_missing"),
        ("resolved_incident", "incident_not_active"),
        ("modified_plan", "review_fingerprint_mismatch"),
        ("ineligible_investigation", "investigation_not_eligible"),
        ("missing_approval", "approval_required"),
        ("rejected_approval", "approval_not_granted"),
        ("replaced_approval", "approval_identity_mismatch"),
        ("lock_freshness_boundary", "fault_state_changed"),
        ("expired_during_lock", "reset_evidence_expired"),
        ("intent_not_ready", "execution_not_ready_for_reset"),
        ("intent_invalid_evidence", "invalid_reset_intent_evidence"),
        ("intent_conflict", "Synthetic reset intent conflict"),
        ("intent_missing_execution", "Execution not found"),
        ("intent_insert_failure", "Synthetic intent insert failure"),
        ("intent_commit_failure", "Sensitive database failure"),
        ("post_commit_fresh", "fault_state_changed"),
        ("post_commit_boundary", "fault_state_changed"),
        ("expired_during_commit", "reset_evidence_expired"),
        ("post_commit_clock_regression", "invalid_evidence_timestamp"),
        ("post_commit_approval_boundary", "fault_state_changed"),
        ("post_commit_approval_expired", "approval_expired"),
        ("post_commit_investigation_boundary", "fault_state_changed"),
        ("post_commit_investigation_expired", "investigation_expired"),
        ("reset_acknowledged", None),
        ("missing_receipt_time", "invalid_reset_acknowledgement_timestamp"),
        ("naive_receipt_time", "invalid_reset_acknowledgement_timestamp"),
        ("receipt_clock_regression", "invalid_reset_acknowledgement_timestamp"),
        ("dispatch_incident_resolved", "incident_not_active"),
        ("dispatch_plan_modified", "review_fingerprint_mismatch"),
        ("dispatch_incident_missing", "authorization_record_missing"),
        ("dispatch_approval_missing", "approval_required"),
        ("dispatch_approval_rejected", "approval_not_granted"),
        ("dispatch_approval_replaced", "approval_identity_mismatch"),
        ("dispatch_evidence_expired", "reset_evidence_expired"),
        ("dispatch_clock_regression", "invalid_evidence_timestamp"),
        ("dispatch_approval_boundary", "fault_state_changed"),
        ("dispatch_approval_expired", "approval_expired"),
        ("dispatch_investigation_boundary", "fault_state_changed"),
        ("dispatch_investigation_expired", "investigation_expired"),
        ("reset_rejected", "reset_rejected"),
        ("reset_timeout", "reset_outcome_unknown"),
        ("reset_server_error", "reset_outcome_unknown"),
        ("reset_invalid_acknowledgement", "invalid_reset_acknowledgement"),
        ("unexpected_reset_exception", "Synthetic reset dispatch failure"),
        ("reset_fault_state_exception", "synthetic_dispatch_failure"),
        ("dispatch_commit_failure", "Sensitive database failure"),
        ("reset_result_write_failure", "Synthetic reset result write failure"),
        ("reset_result_commit_failure", "Sensitive database failure"),
        ("reset_finalization_write_failure", "Synthetic finalization write failure"),
        ("reset_finalization_commit_failure", "Sensitive database failure"),
    ],
)
def test_execution_service_validates_reset_evidence_binding(
    harness,
    scenario,
    expected_error,
):
    inputs = harness.inputs
    attempt = inputs.attempt

    observed_at = OBSERVED_AT
    approval_decided_at = OBSERVED_AT + timedelta(seconds=15)

    if scenario in (
        "post_commit_approval_boundary",
        "post_commit_approval_expired",
        "dispatch_approval_boundary",
        "dispatch_approval_expired",
    ):
        observed_at = NOW - timedelta(minutes=11)

        approval_decided_at = NOW - timedelta(minutes=10) + timedelta(seconds=3)

    elif scenario in (
        "post_commit_investigation_boundary",
        "post_commit_investigation_expired",
        "dispatch_investigation_boundary",
        "dispatch_investigation_expired",
    ):
        observed_at = NOW - timedelta(minutes=15) + timedelta(seconds=3)

        approval_decided_at = NOW - timedelta(minutes=1)

    inputs.incident.first_observed_at = observed_at
    inputs.incident.last_observed_at = observed_at

    inputs.investigation.incident_context["first_observed_at"] = observed_at.isoformat()

    inputs.investigation.incident_context["last_observed_at"] = observed_at.isoformat()

    inputs.investigation.evidence[0]["observed_at"] = observed_at.isoformat()

    inputs.investigation.created_at = observed_at + timedelta(seconds=5)

    attempt.created_at = observed_at + timedelta(seconds=10)

    inputs.investigation.incident_context["fault_state"] = {
        "instance_id": str(uuid4()),
        "generation": 7,
        "mode": "error_rate",
        "changed_at": (observed_at - timedelta(seconds=30)).isoformat(),
    }

    attempt.plan["actions"].append(
        {
            "action": "reset_demo_fault",
            "target_service": "demo-api",
            "reason": "Restore the sandbox",
            "evidence_ids": ["E1"],
        }
    )

    attempt.risk_level = "medium"
    attempt.changes_state = True
    attempt.requires_approval = True

    fingerprint = compute_review_fingerprint(
        attempt=attempt,
        investigation=inputs.investigation,
    )

    inputs.request = ExecutionRequest(
        review_fingerprint=fingerprint,
    )

    inputs.approval = RemediationApproval(
        id=uuid4(),
        remediation_attempt_id=attempt.id,
        reviewer_id=OPERATOR_ID,
        decision="approved",
        reason="Synthetic sandbox recovery approval",
        review_fingerprint=fingerprint,
        fingerprint_version=1,
        decided_at=approval_decided_at,
    )

    harness.dispatcher.get_fault_state.return_value = FaultState.model_validate(
        inputs.investigation.incident_context["fault_state"],
    )

    reviewed_fault = FaultState.model_validate(
        inputs.investigation.incident_context["fault_state"],
    )

    evidence_fault = reviewed_fault

    if scenario == "generation":
        evidence_fault = reviewed_fault.model_copy(
            update={"generation": reviewed_fault.generation + 1},
        )

    elif scenario == "instance":
        evidence_fault = reviewed_fault.model_copy(
            update={"instance_id": uuid4()},
        )

    elif scenario == "mode":
        evidence_fault = reviewed_fault.model_copy(
            update={"mode": "dependency_failure"},
        )

    elif scenario == "changed_at":
        evidence_fault = reviewed_fault.model_copy(
            update={
                "changed_at": (reviewed_fault.changed_at + timedelta(seconds=1)),
            },
        )

    completed_at = NOW
    evidence_evaluation_time = NOW

    if scenario == "freshness_boundary":
        completed_at = NOW + timedelta(seconds=10)

    elif scenario == "expired_after_collection":
        completed_at = NOW + timedelta(seconds=11)

    elif scenario == "future_evaluation":
        evidence_evaluation_time = NOW + timedelta(seconds=1)

    evidence = ResetEvidence(
        fault=evidence_fault,
        evaluation_time=evidence_evaluation_time,
        scraped_at=NOW - timedelta(seconds=5),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=50.0,
        p95_latency_seconds=0.25,
    )

    def collect_evidence(*, authorized_fault, evaluation_time):
        assert authorized_fault == reviewed_fault
        assert evaluation_time == NOW

        harness.clock.return_value = completed_at

        overrides = harness.authorization_overrides

        if scenario == "missing_attempt":
            overrides[RemediationAttempt] = None

        elif scenario == "missing_investigation":
            overrides[Investigation] = None

        elif scenario == "missing_incident":
            overrides[Incident] = None

        elif scenario == "resolved_incident":
            updated_incident = deepcopy(inputs.incident)
            updated_incident.status = "resolved"
            overrides[Incident] = updated_incident

        elif scenario == "modified_plan":
            updated_attempt = deepcopy(inputs.attempt)
            updated_attempt.plan["summary"] = "Modified after execution authorization"
            overrides[RemediationAttempt] = updated_attempt

        elif scenario == "ineligible_investigation":
            updated_investigation = deepcopy(inputs.investigation)
            updated_investigation.status = "failed"
            overrides[Investigation] = updated_investigation

        elif scenario == "missing_approval":
            overrides[RemediationApproval] = None

        elif scenario == "rejected_approval":
            updated_approval = deepcopy(inputs.approval)
            updated_approval.decision = "rejected"
            overrides[RemediationApproval] = updated_approval

        elif scenario == "replaced_approval":
            updated_approval = deepcopy(inputs.approval)
            updated_approval.id = uuid4()
            overrides[RemediationApproval] = updated_approval

        return None if scenario == "missing_evidence" else evidence

    harness.dispatcher.collect_reset_evidence.side_effect = collect_evidence

    finished_at = completed_at

    if scenario == "lock_freshness_boundary":
        finished_at = NOW + timedelta(seconds=10)

    elif scenario == "expired_during_lock":
        finished_at = NOW + timedelta(seconds=11)

    elif scenario == "post_commit_clock_regression":
        finished_at = NOW + timedelta(seconds=5)

    post_commit_at = finished_at

    if scenario in (
        "post_commit_fresh",
        "dispatch_clock_regression",
    ):
        post_commit_at = NOW + timedelta(seconds=3)

    elif scenario == "post_commit_boundary":
        post_commit_at = NOW + timedelta(seconds=10)

    elif scenario == "expired_during_commit":
        post_commit_at = NOW + timedelta(seconds=11)

    elif scenario == "post_commit_clock_regression":
        post_commit_at = NOW + timedelta(seconds=4)

    elif scenario in (
        "post_commit_approval_boundary",
        "post_commit_investigation_boundary",
    ):
        post_commit_at = NOW + timedelta(seconds=3)

    elif scenario in (
        "post_commit_approval_expired",
        "post_commit_investigation_expired",
    ):
        post_commit_at = NOW + timedelta(seconds=4)

    def complete_authorization_lock():
        harness.clock.return_value = finished_at

    harness.authorization_lock_hook.side_effect = complete_authorization_lock

    def complete_authorization_commit():
        harness.intent_repository.record_intent.assert_called_once_with(
            inputs.execution_id,
            evidence=evidence,
            intended_at=finished_at,
        )

        def read_post_commit_clock():
            harness.sessions[3].commit.assert_called_once()
            harness.sessions[3].close.assert_called_once()

            return post_commit_at

        harness.clock.return_value = post_commit_at
        harness.clock.side_effect = read_post_commit_clock

    harness.authorization_commit_hook.side_effect = complete_authorization_commit

    dispatch_blocked_scenarios = (
        "dispatch_incident_resolved",
        "dispatch_plan_modified",
        "dispatch_incident_missing",
        "dispatch_approval_missing",
        "dispatch_approval_rejected",
        "dispatch_approval_replaced",
        "dispatch_evidence_expired",
        "dispatch_clock_regression",
        "dispatch_approval_expired",
        "dispatch_investigation_expired",
    )

    dispatch_at = post_commit_at

    if scenario == "dispatch_incident_resolved":
        updated_incident = deepcopy(inputs.incident)
        updated_incident.status = "resolved"

        harness.dispatch_overrides[Incident] = updated_incident

    elif scenario == "dispatch_plan_modified":
        updated_attempt = deepcopy(inputs.attempt)
        updated_attempt.plan["summary"] = "Modified after intent commit"

        harness.dispatch_overrides[RemediationAttempt] = updated_attempt

    elif scenario == "dispatch_incident_missing":
        harness.dispatch_overrides[Incident] = None

    elif scenario == "dispatch_approval_missing":
        harness.dispatch_overrides[RemediationApproval] = None

    elif scenario == "dispatch_approval_rejected":
        updated_approval = deepcopy(inputs.approval)
        updated_approval.decision = "rejected"

        harness.dispatch_overrides[RemediationApproval] = updated_approval

    elif scenario == "dispatch_approval_replaced":
        updated_approval = deepcopy(inputs.approval)
        updated_approval.id = uuid4()

        harness.dispatch_overrides[RemediationApproval] = updated_approval

    elif scenario == "dispatch_evidence_expired":
        dispatch_at = NOW + timedelta(seconds=11)

    elif scenario == "dispatch_clock_regression":
        dispatch_at = post_commit_at - timedelta(seconds=1)

    elif scenario in (
        "dispatch_approval_boundary",
        "dispatch_investigation_boundary",
    ):
        dispatch_at = NOW + timedelta(seconds=3)

    elif scenario in (
        "dispatch_approval_expired",
        "dispatch_investigation_expired",
    ):
        dispatch_at = NOW + timedelta(seconds=4)

    def complete_dispatch_lock():
        harness.sessions[3].commit.assert_called_once()
        harness.sessions[3].close.assert_called_once()

        if scenario == "dispatch_clock_regression":
            assert post_commit_at == NOW + timedelta(seconds=3)
            assert dispatch_at == NOW + timedelta(seconds=2)
            assert dispatch_at < post_commit_at

        harness.clock.side_effect = None
        harness.clock.return_value = dispatch_at

    harness.dispatch_lock_hook.side_effect = complete_dispatch_lock

    def record_intent(execution_id, *, evidence, intended_at):
        assert execution_id == inputs.execution_id
        assert evidence.fault == reviewed_fault
        assert intended_at == finished_at

        assert len(harness.sessions) == 4

        for session in harness.sessions[:3]:
            session.commit.assert_called_once()
            session.close.assert_called_once()

        authorization_session = harness.sessions[3]

        authorization_session.scalar.assert_called_once()
        authorization_session.commit.assert_not_called()
        authorization_session.close.assert_not_called()
        authorization_session.rollback.assert_not_called()

        assert harness.repository.record_action_result.call_count == 2
        assert harness.dispatcher.execute.call_count == 2

        harness.repository.finish.assert_not_called()

        if scenario in (
            "intent_not_ready",
            "intent_invalid_evidence",
        ):
            raise ExecutionSafetyError(expected_error)

        if scenario == "intent_conflict":
            raise ExecutionConflictError(expected_error)

        if scenario == "intent_missing_execution":
            raise LookupError(expected_error)

        if scenario == "intent_insert_failure":
            raise SQLAlchemyError(expected_error)

        return execution_id

    harness.intent_repository.record_intent.side_effect = record_intent

    reset_outcomes = {
        "reset_rejected": ("failed", 403),
        "reset_timeout": ("indeterminate", None),
        "reset_server_error": ("indeterminate", 500),
        "reset_invalid_acknowledgement": ("indeterminate", 200),
    }

    reset_http = Mock(spec=httpx.Client)

    fault_client = FaultControlClient(
        demo_http=reset_http,
        fault_token="synthetic-reset-token",
    )

    invalid_receipt_times = {
        "missing_receipt_time": None,
        "naive_receipt_time": dispatch_at.replace(tzinfo=None),
        "receipt_clock_regression": dispatch_at - timedelta(seconds=1),
    }

    dispatch_failure_scenarios = {
        "unexpected_reset_exception": RuntimeError,
        "reset_fault_state_exception": FaultStateError,
        "dispatch_commit_failure": SQLAlchemyError,
        **dict.fromkeys(
            invalid_receipt_times,
            ExecutionSafetyError,
        ),
    }

    persistence_failure_scenarios = (
        "reset_result_write_failure",
        "reset_result_commit_failure",
        "reset_finalization_write_failure",
        "reset_finalization_commit_failure",
    )

    dispatch_scenarios = (
        "matching",
        "freshness_boundary",
        "lock_freshness_boundary",
        "post_commit_fresh",
        "post_commit_boundary",
        "post_commit_approval_boundary",
        "post_commit_investigation_boundary",
        "reset_acknowledged",
        "dispatch_approval_boundary",
        "dispatch_investigation_boundary",
        *reset_outcomes,
        *dispatch_failure_scenarios,
        *persistence_failure_scenarios,
    )

    dispatch_expected = scenario in dispatch_scenarios

    reset_result = {
        "action": "reset_demo_fault",
        "status": "blocked",
        "error_code": "fault_state_changed",
        "details": {
            "service_name": "demo-api",
            "before": reviewed_fault.model_dump(mode="json"),
            "http_status": 409,
        },
    }

    acknowledgement_scenarios = (
        "reset_acknowledged",
        "reset_result_write_failure",
        "reset_result_commit_failure",
    )

    received_at = dispatch_at + timedelta(seconds=2)

    if scenario in (
        *acknowledgement_scenarios,
        "dispatch_commit_failure",
        *invalid_receipt_times,
    ):
        recovered_fault = reviewed_fault.model_copy(
            update={
                "generation": reviewed_fault.generation + 1,
                "mode": "normal",
                "changed_at": post_commit_at,
            },
        )

        reset_result = {
            "action": "reset_demo_fault",
            "status": "succeeded",
            "details": {
                "service_name": "demo-api",
                "before": reviewed_fault.model_dump(mode="json"),
                "after": recovered_fault.model_dump(mode="json"),
            },
        }

    if scenario in reset_outcomes:
        reset_status, http_status = reset_outcomes[scenario]

        reset_result = {
            "action": "reset_demo_fault",
            "status": reset_status,
            "error_code": expected_error,
            "details": {
                "service_name": "demo-api",
                "before": reviewed_fault.model_dump(mode="json"),
            },
        }

        if scenario == "reset_timeout":
            reset_http.post.side_effect = httpx.ReadTimeout(
                "Synthetic reset request timeout",
            )

        else:
            reset_http.post.return_value = httpx.Response(
                status_code=http_status,
                json={"unexpected": True},
            )

            if http_status != 200:
                reset_result["details"]["http_status"] = http_status

    execute_diagnostic = harness.dispatcher.execute.side_effect

    def execute_action(
        action,
        *,
        evaluation_time,
        expected_fault=None,
    ):
        if action.action != "reset_demo_fault":
            assert expected_fault is None

            return execute_diagnostic(
                action,
                evaluation_time=evaluation_time,
            )

        assert dispatch_expected
        assert expected_fault == reviewed_fault
        assert evaluation_time == dispatch_at

        assert len(harness.sessions) == 5

        for session in harness.sessions[:4]:
            session.commit.assert_called_once()
            session.close.assert_called_once()
            session.rollback.assert_not_called()

        dispatch_session = harness.sessions[4]

        dispatch_session.get.assert_called()
        dispatch_session.scalar.assert_called_once()
        dispatch_session.commit.assert_not_called()
        dispatch_session.rollback.assert_not_called()
        dispatch_session.close.assert_not_called()

        harness.dispatch_lock_hook.assert_called_once()

        harness.authorization_commit_hook.assert_called_once()

        harness.intent_repository.record_intent.assert_called_once_with(
            inputs.execution_id,
            evidence=evidence,
            intended_at=finished_at,
        )

        assert harness.repository.record_action_result.call_count == 2

        harness.repository.finish.assert_not_called()

        if scenario == "unexpected_reset_exception":
            raise RuntimeError(expected_error)

        if scenario == "reset_fault_state_exception":
            raise FaultStateError(expected_error)

        if scenario in reset_outcomes:
            return fault_client.reset_demo_fault(
                expected_state=expected_fault,
            )

        if scenario in invalid_receipt_times:
            harness.clock.return_value = invalid_receipt_times[scenario]

        elif scenario in acknowledgement_scenarios:
            harness.clock.return_value = received_at

            original_commit = dispatch_session.commit.side_effect

            def complete_dispatch_commit():
                original_commit()

                harness.clock.return_value = received_at + timedelta(seconds=5)

            dispatch_session.commit.side_effect = complete_dispatch_commit

        return reset_result

    harness.dispatcher.execute.side_effect = execute_action

    if scenario == "intent_commit_failure":
        harness.commit_failures.add(3)

    if scenario == "dispatch_commit_failure":
        harness.commit_failures.add(4)

    if scenario == "reset_result_write_failure":
        harness.repository.record_reset_acknowledgement.side_effect = SQLAlchemyError(
            expected_error
        )

    elif scenario == "reset_result_commit_failure":
        harness.commit_failures.add(5)

    elif scenario == "reset_finalization_write_failure":
        harness.repository.finish.side_effect = SQLAlchemyError(
            expected_error,
        )

    elif scenario == "reset_finalization_commit_failure":
        harness.commit_failures.add(6)

    propagated_errors = {
        "intent_conflict": ExecutionConflictError,
        "intent_missing_execution": LookupError,
        "intent_insert_failure": SQLAlchemyError,
        "intent_commit_failure": SQLAlchemyError,
    }

    if scenario in propagated_errors:
        with pytest.raises(
            propagated_errors[scenario],
            match=expected_error,
        ):
            run_execution(harness)

        assert len(harness.sessions) == 4

        authorization_session = harness.sessions[3]

        harness.intent_repository_constructor.assert_called_once_with(
            authorization_session,
        )

        harness.intent_repository.record_intent.assert_called_once_with(
            inputs.execution_id,
            evidence=evidence,
            intended_at=finished_at,
        )

        if scenario == "intent_commit_failure":
            authorization_session.commit.assert_called_once()
        else:
            authorization_session.commit.assert_not_called()

        authorization_session.rollback.assert_called_once()
        authorization_session.close.assert_called_once()

        assert [
            invocation.args[0].action
            for invocation in harness.dispatcher.execute.call_args_list
        ] == list(DIAGNOSTIC_ACTIONS)

        assert harness.repository.record_action_result.call_args_list == [
            call(
                inputs.execution_id,
                action_index=index,
                result=make_action_result(action),
            )
            for index, action in enumerate(DIAGNOSTIC_ACTIONS)
        ]

        harness.repository.finish.assert_not_called()
        harness.authorization_commit_hook.assert_not_called()

        return

    if scenario in dispatch_failure_scenarios:
        with pytest.raises(
            dispatch_failure_scenarios[scenario],
            match=expected_error,
        ):
            run_execution(harness)

        harness.repository.record_reset_acknowledgement.assert_not_called()

        harness.dispatcher.verify_recovery.assert_not_called()

        assert len(harness.sessions) == 5

        for session in harness.sessions[:4]:
            session.commit.assert_called_once()
            session.rollback.assert_not_called()
            session.close.assert_called_once()

        dispatch_session = harness.sessions[4]

        if scenario == "dispatch_commit_failure":
            dispatch_session.commit.assert_called_once()

        else:
            dispatch_session.commit.assert_not_called()

        dispatch_session.rollback.assert_called_once()
        dispatch_session.close.assert_called_once()

        harness.authorization_commit_hook.assert_called_once()
        harness.dispatch_lock_hook.assert_called_once()

        harness.intent_repository_constructor.assert_called_once_with(
            harness.sessions[3],
        )

        harness.intent_repository.record_intent.assert_called_once_with(
            inputs.execution_id,
            evidence=evidence,
            intended_at=finished_at,
        )

        assert [
            invocation.args[0].action
            for invocation in harness.dispatcher.execute.call_args_list
        ] == [
            *DIAGNOSTIC_ACTIONS,
            "reset_demo_fault",
        ]

        assert harness.dispatcher.execute.call_count == 3

        assert harness.dispatcher.execute.call_args.kwargs == {
            "evaluation_time": dispatch_at,
            "expected_fault": reviewed_fault,
        }

        assert harness.repository.record_action_result.call_args_list == [
            call(
                inputs.execution_id,
                action_index=index,
                result=make_action_result(action),
            )
            for index, action in enumerate(DIAGNOSTIC_ACTIONS)
        ]

        harness.repository.finish.assert_not_called()

        return

    if scenario in persistence_failure_scenarios:
        with pytest.raises(
            SQLAlchemyError,
            match=expected_error,
        ):
            run_execution(harness)

        finalization_expected = scenario in (
            "reset_finalization_write_failure",
            "reset_finalization_commit_failure",
        )

        assert len(harness.sessions) == (7 if finalization_expected else 6)

        for session in harness.sessions[:-1]:
            session.commit.assert_called_once()
            session.rollback.assert_not_called()
            session.close.assert_called_once()

        failed_session = harness.sessions[-1]

        if scenario in (
            "reset_result_commit_failure",
            "reset_finalization_commit_failure",
        ):
            failed_session.commit.assert_called_once()

        else:
            failed_session.commit.assert_not_called()

        failed_session.rollback.assert_called_once()
        failed_session.close.assert_called_once()

        harness.authorization_commit_hook.assert_called_once()
        harness.dispatch_lock_hook.assert_called_once()

        harness.intent_repository_constructor.assert_called_once_with(
            harness.sessions[3],
        )

        harness.intent_repository.record_intent.assert_called_once_with(
            inputs.execution_id,
            evidence=evidence,
            intended_at=finished_at,
        )

        harness.dispatcher.get_fault_state.assert_called_once_with()

        harness.dispatcher.collect_reset_evidence.assert_called_once_with(
            authorized_fault=reviewed_fault,
            evaluation_time=NOW,
        )

        assert [
            invocation.args[0].action
            for invocation in harness.dispatcher.execute.call_args_list
        ] == [
            *DIAGNOSTIC_ACTIONS,
            "reset_demo_fault",
        ]

        assert harness.dispatcher.execute.call_count == 3

        assert harness.dispatcher.execute.call_args.kwargs == {
            "evaluation_time": dispatch_at,
            "expected_fault": reviewed_fault,
        }

        expected_results = [
            call(
                inputs.execution_id,
                action_index=index,
                result=make_action_result(action),
            )
            for index, action in enumerate(DIAGNOSTIC_ACTIONS)
        ]

        if finalization_expected:
            expected_results.append(
                call(
                    inputs.execution_id,
                    action_index=2,
                    result=reset_result,
                )
            )

            harness.repository.record_reset_acknowledgement.assert_not_called()

            harness.repository.finish.assert_called_once_with(
                inputs.execution_id,
                status="blocked",
                finished_at=dispatch_at,
                error_code="fault_state_changed",
                verification_result=None,
            )

        else:
            harness.repository.record_reset_acknowledgement.assert_called_once_with(
                inputs.execution_id,
                action_index=2,
                result=reset_result,
                acknowledgement_received_at=received_at,
            )

            harness.repository.finish.assert_not_called()

        assert (
            harness.repository.record_action_result.call_args_list == expected_results
        )

        harness.dispatcher.verify_recovery.assert_not_called()

        return

    execution_id = run_execution(harness)

    assert execution_id == inputs.execution_id

    harness.dispatcher.get_fault_state.assert_called_once_with()

    harness.dispatcher.collect_reset_evidence.assert_called_once_with(
        authorized_fault=FaultState.model_validate(
            inputs.investigation.incident_context["fault_state"],
        ),
        evaluation_time=NOW,
    )

    harness.repository.reserve.assert_called_once_with(
        attempt=attempt,
        approval_id=inputs.approval.id,
        operator_id=OPERATOR_ID,
        review_fingerprint=fingerprint,
    )

    harness.repository.claim.assert_called_once_with(
        execution_id,
        started_at=NOW,
    )

    expected_actions = list(DIAGNOSTIC_ACTIONS)

    if dispatch_expected:
        expected_actions.append("reset_demo_fault")

    assert harness.dispatcher.execute.call_count == len(
        expected_actions,
    )

    assert [
        invocation.args[0].action
        for invocation in harness.dispatcher.execute.call_args_list
    ] == expected_actions

    if dispatch_expected:
        reset_invocation = harness.dispatcher.execute.call_args_list[-1]

        assert reset_invocation.kwargs == {
            "evaluation_time": dispatch_at,
            "expected_fault": reviewed_fault,
        }

    if scenario in reset_outcomes:
        reset_http.post.assert_called_once_with(
            "/internal/faults/reset",
            headers={
                "X-Demo-Fault-Token": "synthetic-reset-token",
            },
            json={
                "instance_id": str(reviewed_fault.instance_id),
                "generation": reviewed_fault.generation,
            },
            follow_redirects=False,
        )

    else:
        reset_http.post.assert_not_called()

    if dispatch_expected:
        expected_reset_result = reset_result

    else:
        expected_reset_result = {
            "action": "reset_demo_fault",
            "status": "blocked",
            "error_code": expected_error,
            "details": {
                "service_name": "demo-api",
            },
        }

    expected_results = [
        call(
            execution_id,
            action_index=index,
            result=make_action_result(action),
        )
        for index, action in enumerate(DIAGNOSTIC_ACTIONS)
    ]

    if scenario == "reset_acknowledged":
        harness.repository.record_reset_acknowledgement.assert_called_once_with(
            execution_id,
            action_index=2,
            result=reset_result,
            acknowledgement_received_at=received_at,
        )

        harness.repository.finish.assert_not_called()

        assert len(harness.sessions) == 6

        assert harness.repository_constructor.call_args == call(harness.sessions[5])

    else:
        expected_results.append(
            call(
                execution_id,
                action_index=2,
                result=expected_reset_result,
            )
        )

        harness.repository.record_reset_acknowledgement.assert_not_called()

        expected_execution_status = (
            reset_outcomes[scenario][0] if scenario in reset_outcomes else "blocked"
        )

        harness.repository.finish.assert_called_once_with(
            execution_id,
            status=expected_execution_status,
            finished_at=dispatch_at,
            error_code=expected_error,
            verification_result=None,
        )

    assert harness.repository.record_action_result.call_args_list == expected_results

    harness.dispatcher.verify_recovery.assert_not_called()

    committed_intent_scenarios = (
        "matching",
        "freshness_boundary",
        "lock_freshness_boundary",
        "post_commit_fresh",
        "post_commit_boundary",
        "expired_during_commit",
        "post_commit_clock_regression",
        "post_commit_approval_boundary",
        "post_commit_approval_expired",
        "post_commit_investigation_boundary",
        "post_commit_investigation_expired",
        "reset_acknowledged",
        "dispatch_approval_boundary",
        "dispatch_investigation_boundary",
        *reset_outcomes,
        *dispatch_blocked_scenarios,
    )

    final_authorization_expected = (
        dispatch_expected or scenario in dispatch_blocked_scenarios
    )

    if scenario in committed_intent_scenarios:
        expected_session_count = (
            6
            if scenario == "reset_acknowledged"
            else (7 if final_authorization_expected else 6)
        )

        assert len(harness.sessions) == expected_session_count

        authorization_session = harness.sessions[3]

        harness.intent_repository_constructor.assert_called_once_with(
            authorization_session,
        )

        harness.intent_repository.record_intent.assert_called_once_with(
            execution_id,
            evidence=evidence,
            intended_at=finished_at,
        )

        assert (
            harness.intent_repository.record_intent.call_args.kwargs["evidence"]
            is evidence
        )

        assert authorization_session.get.call_args_list == [
            call(
                RemediationAttempt,
                attempt.id,
                with_for_update=True,
                populate_existing=True,
            ),
            call(
                Investigation,
                inputs.investigation.id,
                with_for_update=True,
                populate_existing=True,
            ),
            call(
                Incident,
                inputs.incident.id,
                with_for_update=True,
                populate_existing=True,
            ),
        ]

        authorization_session.scalar.assert_called_once()

        approval_statement = authorization_session.scalar.call_args.args[0]

        compiled_statement = str(
            approval_statement.compile(
                dialect=postgresql.dialect(),
            ),
        )

        assert "FOR UPDATE" in compiled_statement

        assert (
            approval_statement.get_execution_options().get(
                "populate_existing",
            )
            is True
        )

        authorization_session.commit.assert_called_once()
        authorization_session.close.assert_called_once()
        harness.authorization_commit_hook.assert_called_once()
        if final_authorization_expected:
            dispatch_session = harness.sessions[4]

            assert dispatch_session.get.call_args_list == [
                call(
                    RemediationAttempt,
                    attempt.id,
                    with_for_update=True,
                    populate_existing=True,
                ),
                call(
                    Investigation,
                    inputs.investigation.id,
                    with_for_update=True,
                    populate_existing=True,
                ),
                call(
                    Incident,
                    inputs.incident.id,
                    with_for_update=True,
                    populate_existing=True,
                ),
            ]

            if scenario == "dispatch_incident_missing":
                dispatch_session.scalar.assert_not_called()
                harness.dispatch_lock_hook.assert_not_called()

            else:
                dispatch_session.scalar.assert_called_once()
                harness.dispatch_lock_hook.assert_called_once()

                dispatch_statement = dispatch_session.scalar.call_args.args[0]

                assert "FOR UPDATE" in str(
                    dispatch_statement.compile(
                        dialect=postgresql.dialect(),
                    )
                )

                assert (
                    dispatch_statement.get_execution_options().get(
                        "populate_existing",
                    )
                    is True
                )

    elif harness.authorization_overrides or scenario in (
        "expired_during_lock",
        "intent_not_ready",
        "intent_invalid_evidence",
    ):
        assert len(harness.sessions) == 6

        authorization_session = harness.sessions[3]

        authorization_session.commit.assert_not_called()
        authorization_session.rollback.assert_called_once()
        authorization_session.close.assert_called_once()

    else:
        assert len(harness.sessions) == 5

    for index, session in enumerate(harness.sessions):
        if index == 3 and (
            harness.authorization_overrides
            or scenario
            in (
                "expired_during_lock",
                "intent_not_ready",
                "intent_invalid_evidence",
            )
        ):
            session.commit.assert_not_called()
            session.rollback.assert_called_once()

        elif index == 4 and scenario in dispatch_blocked_scenarios:
            session.commit.assert_not_called()
            session.rollback.assert_called_once()

        else:
            session.commit.assert_called_once()
            session.rollback.assert_not_called()

        session.close.assert_called_once()

    if scenario in (
        "intent_not_ready",
        "intent_invalid_evidence",
    ):
        harness.intent_repository_constructor.assert_called_once_with(
            harness.sessions[3],
        )

        harness.intent_repository.record_intent.assert_called_once_with(
            execution_id,
            evidence=evidence,
            intended_at=finished_at,
        )

    elif scenario not in committed_intent_scenarios:
        harness.intent_repository_constructor.assert_not_called()
        harness.intent_repository.record_intent.assert_not_called()

    if scenario not in committed_intent_scenarios:
        harness.authorization_commit_hook.assert_not_called()


@pytest.mark.parametrize(
    "failed_operation",
    [
        "reserve",
        "claim",
    ],
)
def test_execution_service_stops_on_execution_conflict(
    harness,
    failed_operation,
):
    operation = getattr(
        harness.repository,
        failed_operation,
    )

    operation.side_effect = ExecutionConflictError("Synthetic execution conflict")

    with pytest.raises(ExecutionConflictError):
        run_execution(harness)

    assert len(harness.sessions) == 1

    harness.sessions[0].commit.assert_not_called()
    harness.sessions[0].rollback.assert_called_once()
    harness.sessions[0].close.assert_called_once()

    harness.dispatcher.execute.assert_not_called()

    harness.repository.record_action_result.assert_not_called()

    harness.repository.finish.assert_not_called()


def test_execution_service_never_dispatches_before_claim_commit(
    harness,
):
    harness.commit_failures.add(0)

    with pytest.raises(SQLAlchemyError):
        run_execution(harness)

    harness.repository.reserve.assert_called_once()
    harness.repository.claim.assert_called_once()

    harness.sessions[0].commit.assert_called_once()
    harness.sessions[0].rollback.assert_called_once()
    harness.sessions[0].close.assert_called_once()

    harness.dispatcher.execute.assert_not_called()

    harness.repository.finish.assert_not_called()


@pytest.mark.parametrize(
    "status",
    [
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_execution_service_stops_after_unsuccessful_action(
    harness,
    status,
):
    result = make_action_result(
        DIAGNOSTIC_ACTIONS[0],
        status=status,
    )

    harness.dispatcher.execute.side_effect = None

    harness.dispatcher.execute.return_value = result

    execution_id = run_execution(harness)

    assert execution_id == harness.inputs.execution_id

    harness.dispatcher.execute.assert_called_once()

    harness.repository.record_action_result.assert_called_once_with(
        execution_id,
        action_index=0,
        result=result,
    )

    harness.repository.finish.assert_called_once_with(
        execution_id,
        status=status,
        finished_at=NOW,
        error_code="synthetic_action_error",
        verification_result=None,
    )

    assert len(harness.sessions) == 3

    for session in harness.sessions:
        session.commit.assert_called_once()
        session.close.assert_called_once()


def test_execution_service_stops_if_action_persistence_fails(
    harness,
):
    harness.commit_failures.add(1)

    with pytest.raises(SQLAlchemyError):
        run_execution(harness)

    harness.dispatcher.execute.assert_called_once()

    harness.repository.record_action_result.assert_called_once()

    harness.repository.finish.assert_not_called()

    assert len(harness.sessions) == 2

    harness.sessions[1].rollback.assert_called_once()
    harness.sessions[1].close.assert_called_once()


def test_execution_service_does_not_retry_unexpected_dispatch_failure(
    harness,
):
    harness.dispatcher.execute.side_effect = RuntimeError(
        "Unexpected diagnostic handler failure"
    )

    with pytest.raises(RuntimeError):
        run_execution(harness)

    harness.dispatcher.execute.assert_called_once()

    harness.repository.record_action_result.assert_not_called()

    harness.repository.finish.assert_not_called()

    assert len(harness.sessions) == 1

    harness.sessions[0].commit.assert_called_once()
    harness.sessions[0].close.assert_called_once()


@pytest.mark.parametrize(
    "result",
    [
        [],
        {
            "action": "reset_demo_fault",
            "status": "succeeded",
        },
        {
            "action": "check_service_health",
            "status": "unknown",
        },
        {
            "action": "check_service_health",
            "status": "succeeded",
            "error_code": "unexpected_error",
        },
        {
            "action": "check_service_health",
            "status": "failed",
        },
        {
            "action": "check_service_health",
            "status": "failed",
            "error_code": "   ",
        },
    ],
)
def test_execution_service_rejects_invalid_action_result(
    harness,
    result,
):
    harness.dispatcher.execute.side_effect = None

    harness.dispatcher.execute.return_value = result

    with pytest.raises(ValueError):
        run_execution(harness)

    harness.dispatcher.execute.assert_called_once()

    harness.repository.record_action_result.assert_not_called()

    harness.repository.finish.assert_not_called()

    assert len(harness.sessions) == 1

    harness.sessions[0].commit.assert_called_once()

    harness.sessions[0].close.assert_called_once()


def test_execution_service_approved_reset_stops_after_failed_diagnostic(
    harness,
):
    inputs = harness.inputs
    attempt = inputs.attempt

    inputs.investigation.incident_context["fault_state"] = {
        "instance_id": str(uuid4()),
        "generation": 7,
        "mode": "error_rate",
        "changed_at": (OBSERVED_AT - timedelta(seconds=30)).isoformat(),
    }

    attempt.plan["actions"].append(
        {
            "action": "reset_demo_fault",
            "target_service": "demo-api",
            "reason": "Restore the sandbox",
            "evidence_ids": ["E1"],
        }
    )

    attempt.plan["limitations"] = [
        "Recovery requires independent verification",
    ]

    attempt.risk_level = "medium"
    attempt.changes_state = True
    attempt.requires_approval = True

    fingerprint = compute_review_fingerprint(
        attempt=attempt,
        investigation=inputs.investigation,
    )

    inputs.request = ExecutionRequest(
        review_fingerprint=fingerprint,
    )

    inputs.approval = RemediationApproval(
        id=uuid4(),
        remediation_attempt_id=attempt.id,
        reviewer_id=OPERATOR_ID,
        decision="approved",
        reason="Synthetic sandbox recovery approval",
        review_fingerprint=fingerprint,
        fingerprint_version=1,
        decided_at=OBSERVED_AT + timedelta(seconds=15),
    )

    result = make_action_result(
        "check_service_health",
        status="failed",
    )

    def execute_action(action, *, evaluation_time):
        assert action.action == "check_service_health"
        assert evaluation_time == NOW

        assert len(harness.sessions) == 1
        harness.sessions[0].commit.assert_called_once()
        harness.sessions[0].close.assert_called_once()

        return result

    harness.dispatcher.execute.side_effect = execute_action

    execution_id = run_execution(harness)

    assert execution_id == inputs.execution_id

    harness.repository.reserve.assert_called_once_with(
        attempt=attempt,
        approval_id=inputs.approval.id,
        operator_id=OPERATOR_ID,
        review_fingerprint=fingerprint,
    )

    harness.repository.claim.assert_called_once_with(
        execution_id,
        started_at=NOW,
    )

    harness.dispatcher.execute.assert_called_once()

    harness.dispatcher.get_fault_state.assert_not_called()

    harness.dispatcher.collect_reset_evidence.assert_not_called()

    harness.repository.record_action_result.assert_called_once_with(
        execution_id,
        action_index=0,
        result=result,
    )

    harness.repository.finish.assert_called_once_with(
        execution_id,
        status="failed",
        finished_at=NOW,
        error_code="synthetic_action_error",
        verification_result=None,
    )

    assert len(harness.sessions) == 3

    for session in harness.sessions:
        session.commit.assert_called_once()
        session.close.assert_called_once()
        session.rollback.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("generation", "fault_episode_mismatch"),
        ("instance", "fault_episode_mismatch"),
        ("mode", "fault_episode_mismatch"),
        ("changed_at", "fault_episode_mismatch"),
        ("cleared", "fault_episode_mismatch"),
        ("normal", "fault_not_active"),
        ("missing_binding", "fault_binding_required"),
        ("invalid_snapshot", "invalid_fault_state"),
        ("transport_failure", "fault_state_request_failed"),
        ("http_failure", "fault_state_http_error"),
        ("invalid_response", "invalid_fault_state"),
        ("future_approval", "invalid_authorization_timestamps"),
    ],
)
def test_execution_service_blocks_unauthorized_live_fault(
    harness,
    scenario,
    expected_error,
):
    inputs = harness.inputs
    attempt = inputs.attempt

    reviewed_fault = FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="error_rate",
        changed_at=OBSERVED_AT - timedelta(seconds=30),
    )

    live_fault = reviewed_fault

    if scenario == "generation":
        live_fault = reviewed_fault.model_copy(
            update={"generation": 8},
        )

    elif scenario == "instance":
        live_fault = reviewed_fault.model_copy(
            update={"instance_id": uuid4()},
        )

    elif scenario == "mode":
        live_fault = reviewed_fault.model_copy(
            update={"mode": "dependency_failure"},
        )

    elif scenario == "changed_at":
        live_fault = reviewed_fault.model_copy(
            update={
                "changed_at": (reviewed_fault.changed_at + timedelta(seconds=1)),
            },
        )

    elif scenario == "cleared":
        live_fault = reviewed_fault.model_copy(
            update={
                "generation": 8,
                "mode": "normal",
                "changed_at": OBSERVED_AT + timedelta(seconds=20),
            },
        )

    elif scenario == "normal":
        reviewed_fault = reviewed_fault.model_copy(
            update={"mode": "normal"},
        )
        live_fault = reviewed_fault

    elif scenario == "invalid_snapshot":
        live_fault = reviewed_fault.model_copy(
            update={"generation": True},
        )

    if scenario != "missing_binding":
        inputs.investigation.incident_context["fault_state"] = (
            reviewed_fault.model_dump(mode="json")
        )

    attempt.plan["actions"].append(
        {
            "action": "reset_demo_fault",
            "target_service": "demo-api",
            "reason": "Restore the sandbox",
            "evidence_ids": ["E1"],
        }
    )

    attempt.plan["limitations"] = [
        "Recovery requires independent verification",
    ]

    attempt.risk_level = "medium"
    attempt.changes_state = True
    attempt.requires_approval = True

    fingerprint = compute_review_fingerprint(
        attempt=attempt,
        investigation=inputs.investigation,
    )

    inputs.request = ExecutionRequest(
        review_fingerprint=fingerprint,
    )

    inputs.approval = RemediationApproval(
        id=uuid4(),
        remediation_attempt_id=attempt.id,
        reviewer_id=OPERATOR_ID,
        decision="approved",
        reason="Synthetic sandbox recovery approval",
        review_fingerprint=fingerprint,
        fingerprint_version=1,
        decided_at=OBSERVED_AT + timedelta(seconds=15),
    )

    if scenario == "future_approval":
        inputs.approval.decided_at = NOW + timedelta(seconds=1)

    def get_fault_state():
        assert harness.dispatcher.execute.call_count == 2
        assert harness.repository.record_action_result.call_count == 2

        assert len(harness.sessions) == 3

        for session in harness.sessions:
            session.commit.assert_called_once()
            session.close.assert_called_once()

        if scenario in (
            "transport_failure",
            "http_failure",
            "invalid_response",
        ):
            raise FaultStateError(expected_error)

        return live_fault

    harness.dispatcher.get_fault_state.side_effect = get_fault_state

    execution_id = run_execution(harness)

    assert execution_id == inputs.execution_id

    harness.dispatcher.get_fault_state.assert_called_once_with()

    harness.dispatcher.collect_reset_evidence.assert_not_called()

    assert [
        invocation.args[0].action
        for invocation in (harness.dispatcher.execute.call_args_list)
    ] == list(DIAGNOSTIC_ACTIONS)

    blocked_result = {
        "action": "reset_demo_fault",
        "status": "blocked",
        "error_code": expected_error,
        "details": {
            "service_name": "demo-api",
        },
    }

    assert harness.repository.record_action_result.call_args_list == [
        call(
            execution_id,
            action_index=0,
            result=make_action_result("check_service_health"),
        ),
        call(
            execution_id,
            action_index=1,
            result=make_action_result("inspect_service_metrics"),
        ),
        call(
            execution_id,
            action_index=2,
            result=blocked_result,
        ),
    ]

    harness.repository.finish.assert_called_once_with(
        execution_id,
        status="blocked",
        finished_at=NOW,
        error_code=expected_error,
        verification_result=None,
    )

    assert len(harness.sessions) == 5

    for session in harness.sessions:
        session.commit.assert_called_once()
        session.close.assert_called_once()
        session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "expected_error",
    [
        "scrape_query_failed",
        "scrape_evidence_missing",
        "invalid_scrape_evidence",
        "scrape_target_mismatch",
        "scrape_not_fresh",
        "scrape_timestamp_mismatch",
        "metric_window_incomplete",
        "invalid_evidence_timestamp",
        "fault_window_incomplete",
        "reset_metrics_unavailable",
        "target_not_available",
        "insufficient_workload_traffic",
        "fault_not_confirmed",
    ],
)
def test_execution_service_blocks_reset_when_evidence_collection_fails(
    harness,
    expected_error,
):
    inputs = harness.inputs
    attempt = inputs.attempt

    reviewed_fault = FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="error_rate",
        changed_at=OBSERVED_AT - timedelta(seconds=30),
    )

    inputs.investigation.incident_context["fault_state"] = reviewed_fault.model_dump(
        mode="json"
    )

    attempt.plan["actions"].append(
        {
            "action": "reset_demo_fault",
            "target_service": "demo-api",
            "reason": "Restore the sandbox",
            "evidence_ids": ["E1"],
        }
    )

    attempt.plan["limitations"] = [
        "Recovery requires independent verification",
    ]

    attempt.risk_level = "medium"
    attempt.changes_state = True
    attempt.requires_approval = True

    fingerprint = compute_review_fingerprint(
        attempt=attempt,
        investigation=inputs.investigation,
    )

    inputs.request = ExecutionRequest(
        review_fingerprint=fingerprint,
    )

    inputs.approval = RemediationApproval(
        id=uuid4(),
        remediation_attempt_id=attempt.id,
        reviewer_id=OPERATOR_ID,
        decision="approved",
        reason="Synthetic sandbox recovery approval",
        review_fingerprint=fingerprint,
        fingerprint_version=1,
        decided_at=OBSERVED_AT + timedelta(seconds=15),
    )

    harness.dispatcher.get_fault_state.return_value = reviewed_fault

    def collect_evidence(*, authorized_fault, evaluation_time):
        assert authorized_fault == reviewed_fault
        assert evaluation_time == NOW

        harness.dispatcher.get_fault_state.assert_called_once_with()

        assert harness.dispatcher.execute.call_count == 2
        assert harness.repository.record_action_result.call_count == 2

        assert len(harness.sessions) == 3

        for session in harness.sessions:
            session.commit.assert_called_once()
            session.close.assert_called_once()

        raise ExecutionSafetyError(expected_error)

    harness.dispatcher.collect_reset_evidence = Mock(
        side_effect=collect_evidence,
    )

    execution_id = run_execution(harness)

    assert execution_id == inputs.execution_id

    harness.repository.finish.assert_called_once_with(
        execution_id,
        status="blocked",
        finished_at=NOW,
        error_code=expected_error,
        verification_result=None,
    )

    harness.dispatcher.collect_reset_evidence.assert_called_once_with(
        authorized_fault=reviewed_fault,
        evaluation_time=NOW,
    )

    assert [
        invocation.args[0].action
        for invocation in (harness.dispatcher.execute.call_args_list)
    ] == list(DIAGNOSTIC_ACTIONS)

    blocked_result = {
        "action": "reset_demo_fault",
        "status": "blocked",
        "error_code": expected_error,
        "details": {
            "service_name": "demo-api",
        },
    }

    assert harness.repository.record_action_result.call_args_list == [
        call(
            execution_id,
            action_index=0,
            result=make_action_result("check_service_health"),
        ),
        call(
            execution_id,
            action_index=1,
            result=make_action_result("inspect_service_metrics"),
        ),
        call(
            execution_id,
            action_index=2,
            result=blocked_result,
        ),
    ]

    assert len(harness.sessions) == 5

    for session in harness.sessions:
        session.commit.assert_called_once()
        session.close.assert_called_once()
        session.rollback.assert_not_called()
