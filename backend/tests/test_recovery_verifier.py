from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call
from uuid import uuid4

import httpx
import pytest

from app.observability.prometheus import PrometheusClient
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
    FaultStateError,
)
from app.remediation.recovery_evidence import RecoveryEvidence
from app.remediation.recovery_metrics import RecoveryMetricsEvidence
from app.remediation.recovery_verifier import verify_recovery
from app.remediation.reset_evidence import ResetEvidence

RESET_AT = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)

ACKNOWLEDGED_AT = RESET_AT + timedelta(seconds=1)

NOW = ACKNOWLEDGED_AT + timedelta(seconds=75)

COMPLETED_AT = NOW + timedelta(seconds=1)

TARGET_INSTANCE = "demo-api:8000"


@pytest.fixture
def recovery_verifier_inputs(monkeypatch):
    original_fault = FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="dependency_failure",
        changed_at=RESET_AT - timedelta(minutes=3),
    )

    reset_evidence = ResetEvidence(
        fault=original_fault,
        evaluation_time=RESET_AT - timedelta(seconds=2),
        scraped_at=RESET_AT - timedelta(seconds=5),
        target_instance=TARGET_INSTANCE,
        minimum_sample_count=12,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=100.0,
        p95_latency_seconds=0.12,
    )

    acknowledged_fault = original_fault.model_copy(
        update={
            "generation": 8,
            "mode": "normal",
            "changed_at": RESET_AT,
        },
    )

    metrics = RecoveryMetricsEvidence(
        evaluation_time=NOW,
        scraped_at=NOW - timedelta(seconds=5),
        target_instance=TARGET_INSTANCE,
        minimum_sample_count=12,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=0.0,
        p95_latency_seconds=0.12,
    )

    fault_client = Mock(spec=FaultControlClient)

    fault_client.get_state.return_value = acknowledged_fault

    demo_http = Mock(spec=httpx.Client)

    demo_http.get.return_value = httpx.Response(
        status_code=200,
        json={
            "service": "demo-api",
            "status": "healthy",
        },
    )

    prometheus_client = Mock(spec=PrometheusClient)

    collector = Mock(return_value=metrics)

    monkeypatch.setattr(
        "app.remediation.recovery_verifier.collect_recovery_metrics",
        collector,
    )

    clock = Mock(
        side_effect=[NOW, COMPLETED_AT],
    )

    return {
        "inputs": {
            "reset_evidence": reset_evidence,
            "acknowledged_fault": acknowledged_fault,
            "acknowledgement_received_at": ACKNOWLEDGED_AT,
            "fault_client": fault_client,
            "demo_http": demo_http,
            "prometheus_client": prometheus_client,
            "clock": clock,
        },
        "collector": collector,
        "metrics": metrics,
    }


def test_verify_recovery_collects_independent_evidence(
    recovery_verifier_inputs,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    collector = harness["collector"]

    fault_client = inputs["fault_client"]

    demo_http = inputs["demo_http"]

    events = Mock()

    events.attach_mock(fault_client.get_state, "get_fault_state")

    events.attach_mock(demo_http.get, "check_health")

    events.attach_mock(collector, "collect_metrics")

    evidence = verify_recovery(**inputs)

    assert isinstance(evidence, RecoveryEvidence)

    assert evidence.fault == inputs["acknowledged_fault"]

    assert evidence.evaluation_time == NOW
    assert evidence.scraped_at == NOW - timedelta(seconds=5)
    assert evidence.target_instance == TARGET_INSTANCE
    assert evidence.minimum_sample_count == 12
    assert evidence.health_endpoint_ok is True
    assert evidence.availability == 1.0
    assert evidence.request_rate == 5.0
    assert evidence.error_rate_percent == 0.0
    assert evidence.p95_latency_seconds == 0.12

    assert events.mock_calls == [
        call.get_fault_state(),
        call.check_health(
            "/health",
            follow_redirects=False,
        ),
        call.collect_metrics(
            target_instance=TARGET_INSTANCE,
            recovery_started_at=ACKNOWLEDGED_AT,
            evaluation_time=NOW,
            prometheus_client=inputs["prometheus_client"],
        ),
        call.get_fault_state(),
    ]

    assert inputs["clock"].call_count == 2

    fault_client.reset_demo_fault.assert_not_called()

    demo_http.post.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("premature_verification", "recovery_window_incomplete"),
        ("naive_clock", "invalid_recovery_timestamp"),
        ("naive_acknowledgement_time", "invalid_recovery_timestamp"),
        ("future_acknowledgement_time", "invalid_recovery_timestamp"),
        ("recent_reset", "recovery_window_incomplete"),
    ],
)
def test_verify_recovery_rejects_invalid_observation_window(
    recovery_verifier_inputs,
    scenario,
    expected_error,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    if scenario == "premature_verification":
        inputs["clock"].side_effect = [
            NOW - timedelta(seconds=1),
        ]

    elif scenario == "naive_clock":
        inputs["clock"].side_effect = [
            NOW.replace(tzinfo=None),
        ]

    elif scenario == "naive_acknowledgement_time":
        inputs["acknowledgement_received_at"] = ACKNOWLEDGED_AT.replace(tzinfo=None)

    elif scenario == "future_acknowledgement_time":
        inputs["acknowledgement_received_at"] = NOW + timedelta(seconds=1)

    elif scenario == "recent_reset":
        inputs["acknowledged_fault"] = inputs["acknowledged_fault"].model_copy(
            update={
                "changed_at": NOW - timedelta(seconds=74),
            },
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == expected_error

    inputs["fault_client"].get_state.assert_not_called()

    inputs["demo_http"].get.assert_not_called()

    harness["collector"].assert_not_called()

    inputs["fault_client"].reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    "overrides",
    [
        {"instance_id": uuid4()},
        {"generation": 9},
        {"mode": "error_rate"},
        {"changed_at": RESET_AT + timedelta(seconds=1)},
    ],
)
@pytest.mark.parametrize(
    "stage",
    ["before_collection", "after_collection"],
)
def test_verify_recovery_rejects_changed_fault_state(
    recovery_verifier_inputs,
    overrides,
    stage,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    fault_client = inputs["fault_client"]

    acknowledged_fault = inputs["acknowledged_fault"]

    changed_fault = acknowledged_fault.model_copy(
        update=overrides,
    )

    if stage == "before_collection":
        fault_client.get_state.side_effect = [
            changed_fault,
        ]

    else:
        fault_client.get_state.side_effect = [
            acknowledged_fault,
            changed_fault,
        ]

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == "recovery_fault_state_changed"

    if stage == "before_collection":
        fault_client.get_state.assert_called_once_with()

        inputs["demo_http"].get.assert_not_called()

        harness["collector"].assert_not_called()

    else:
        assert fault_client.get_state.call_count == 2

        harness["collector"].assert_called_once()

    fault_client.reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    "stage",
    ["before_collection", "after_collection"],
)
def test_verify_recovery_handles_fault_state_failure(
    recovery_verifier_inputs,
    stage,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    fault_client = inputs["fault_client"]

    error = FaultStateError(
        "fault_state_request_failed",
    )

    if stage == "before_collection":
        fault_client.get_state.side_effect = error

    else:
        fault_client.get_state.side_effect = [
            inputs["acknowledged_fault"],
            error,
        ]

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == "recovery_fault_state_unavailable"

    if stage == "before_collection":
        inputs["demo_http"].get.assert_not_called()

        harness["collector"].assert_not_called()

    else:
        harness["collector"].assert_called_once()

    fault_client.reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    "scenario",
    [
        "transport_failure",
        "redirect",
        "server_error",
        "invalid_json",
        "unhealthy_response",
        "wrong_service",
    ],
)
def test_verify_recovery_rejects_failed_health_checks(
    recovery_verifier_inputs,
    scenario,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    demo_http = inputs["demo_http"]

    if scenario == "transport_failure":
        demo_http.get.side_effect = httpx.ReadTimeout(
            "Synthetic health request timeout",
        )

    elif scenario == "redirect":
        demo_http.get.return_value = httpx.Response(
            status_code=302,
        )

    elif scenario == "server_error":
        demo_http.get.return_value = httpx.Response(
            status_code=503,
        )

    elif scenario == "invalid_json":
        demo_http.get.return_value = httpx.Response(
            status_code=200,
            content=b"not-json",
        )

    elif scenario == "unhealthy_response":
        demo_http.get.return_value = httpx.Response(
            status_code=200,
            json={
                "service": "demo-api",
                "status": "unhealthy",
            },
        )

    elif scenario == "wrong_service":
        demo_http.get.return_value = httpx.Response(
            status_code=200,
            json={
                "service": "another-api",
                "status": "healthy",
            },
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == "recovery_health_check_failed"

    inputs["fault_client"].get_state.assert_called_once_with()

    demo_http.get.assert_called_once_with(
        "/health",
        follow_redirects=False,
    )

    harness["collector"].assert_not_called()

    inputs["fault_client"].reset_demo_fault.assert_not_called()


def test_verify_recovery_preserves_metrics_collection_failure(
    recovery_verifier_inputs,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    harness["collector"].side_effect = ExecutionSafetyError(
        "scrape_query_failed",
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == "scrape_query_failed"

    inputs["fault_client"].get_state.assert_called_once_with()

    harness["collector"].assert_called_once()

    inputs["fault_client"].reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        (
            {"availability": 0.0},
            "recovery_target_unavailable",
        ),
        (
            {"request_rate": 0.1},
            "insufficient_recovery_traffic",
        ),
        (
            {"error_rate_percent": 25.0},
            "recovery_error_rate_elevated",
        ),
        (
            {"p95_latency_seconds": 0.9},
            "recovery_latency_elevated",
        ),
        (
            {"target_instance": "another-target:8000"},
            "recovery_target_mismatch",
        ),
    ],
)
def test_verify_recovery_rejects_unhealthy_metrics(
    recovery_verifier_inputs,
    overrides,
    expected_error,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    harness["collector"].return_value = replace(
        harness["metrics"],
        **overrides,
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == expected_error

    assert inputs["fault_client"].get_state.call_count == 2

    harness["collector"].assert_called_once()

    inputs["fault_client"].reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    ("completed_at", "expected_error"),
    [
        (
            NOW + timedelta(seconds=11),
            "recovery_evidence_expired",
        ),
        (
            NOW - timedelta(microseconds=1),
            "invalid_recovery_timestamp",
        ),
        (
            COMPLETED_AT.replace(tzinfo=None),
            "invalid_recovery_timestamp",
        ),
    ],
)
def test_verify_recovery_revalidates_completed_evidence(
    recovery_verifier_inputs,
    completed_at,
    expected_error,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    inputs["clock"].side_effect = [
        NOW,
        completed_at,
    ]

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == expected_error

    assert inputs["fault_client"].get_state.call_count == 2

    assert inputs["clock"].call_count == 2

    inputs["fault_client"].reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("missing_reset_evidence", "invalid_recovery_evidence"),
        ("invalid_original_fault", "invalid_recovery_acknowledgement"),
        ("invalid_acknowledged_fault", "invalid_recovery_acknowledgement"),
        ("original_fault_normal", "invalid_recovery_acknowledgement"),
        ("wrong_instance", "invalid_recovery_acknowledgement"),
        ("wrong_generation", "invalid_recovery_acknowledgement"),
        ("wrong_mode", "invalid_recovery_acknowledgement"),
        ("reset_before_evidence", "invalid_recovery_acknowledgement"),
        ("receipt_before_evidence", "invalid_recovery_timestamp"),
        ("future_reset_timestamp", "invalid_recovery_timestamp"),
        ("naive_reset_evidence_timestamp", "invalid_recovery_timestamp"),
    ],
)
def test_verify_recovery_rejects_invalid_reset_context(
    recovery_verifier_inputs,
    scenario,
    expected_error,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    reset_evidence = inputs["reset_evidence"]

    acknowledged_fault = inputs["acknowledged_fault"]

    if scenario == "missing_reset_evidence":
        inputs["reset_evidence"] = None

    elif scenario == "invalid_original_fault":
        inputs["reset_evidence"] = replace(
            reset_evidence,
            fault=reset_evidence.fault.model_copy(
                update={"generation": -1},
            ),
        )

    elif scenario == "invalid_acknowledged_fault":
        inputs["acknowledged_fault"] = acknowledged_fault.model_copy(
            update={"generation": -1},
        )

    elif scenario == "original_fault_normal":
        inputs["reset_evidence"] = replace(
            reset_evidence,
            fault=reset_evidence.fault.model_copy(
                update={"mode": "normal"},
            ),
        )

    elif scenario == "wrong_instance":
        inputs["acknowledged_fault"] = acknowledged_fault.model_copy(
            update={"instance_id": uuid4()},
        )

    elif scenario == "wrong_generation":
        inputs["acknowledged_fault"] = acknowledged_fault.model_copy(
            update={"generation": 9},
        )

    elif scenario == "wrong_mode":
        inputs["acknowledged_fault"] = acknowledged_fault.model_copy(
            update={"mode": "high_latency"},
        )

    elif scenario == "reset_before_evidence":
        inputs["acknowledged_fault"] = acknowledged_fault.model_copy(
            update={
                "changed_at": (reset_evidence.evaluation_time - timedelta(seconds=1)),
            },
        )

    elif scenario == "receipt_before_evidence":
        inputs["acknowledgement_received_at"] = (
            reset_evidence.evaluation_time - timedelta(seconds=1)
        )

    elif scenario == "future_reset_timestamp":
        inputs["acknowledged_fault"] = acknowledged_fault.model_copy(
            update={
                "changed_at": NOW + timedelta(seconds=1),
            },
        )

    elif scenario == "naive_reset_evidence_timestamp":
        inputs["reset_evidence"] = replace(
            reset_evidence,
            evaluation_time=(reset_evidence.evaluation_time.replace(tzinfo=None)),
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == expected_error

    inputs["fault_client"].get_state.assert_not_called()

    inputs["demo_http"].get.assert_not_called()

    harness["collector"].assert_not_called()

    inputs["fault_client"].reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    "stage",
    ["before_collection", "after_collection"],
)
def test_verify_recovery_rejects_malformed_fault_snapshot(
    recovery_verifier_inputs,
    stage,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    acknowledged_fault = inputs["acknowledged_fault"]

    invalid_fault = acknowledged_fault.model_copy(
        update={"generation": -1},
    )

    fault_client = inputs["fault_client"]

    if stage == "before_collection":
        fault_client.get_state.side_effect = [
            invalid_fault,
        ]

    else:
        fault_client.get_state.side_effect = [
            acknowledged_fault,
            invalid_fault,
        ]

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == "recovery_fault_state_changed"

    if stage == "before_collection":
        inputs["demo_http"].get.assert_not_called()

        harness["collector"].assert_not_called()

    else:
        harness["collector"].assert_called_once()

    fault_client.reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("missing_metrics", "invalid_recovery_evidence"),
        ("stale_evaluation_time", "invalid_recovery_timestamp"),
        ("future_evaluation_time", "invalid_recovery_timestamp"),
    ],
)
def test_verify_recovery_rejects_invalid_metrics_evidence(
    recovery_verifier_inputs,
    scenario,
    expected_error,
):
    harness = recovery_verifier_inputs

    inputs = harness["inputs"]

    if scenario == "missing_metrics":
        harness["collector"].return_value = None

    elif scenario == "stale_evaluation_time":
        harness["collector"].return_value = replace(
            harness["metrics"],
            evaluation_time=NOW - timedelta(seconds=1),
        )

    else:
        harness["collector"].return_value = replace(
            harness["metrics"],
            evaluation_time=NOW + timedelta(seconds=1),
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        verify_recovery(**inputs)

    assert captured.value.code == expected_error

    inputs["fault_client"].get_state.assert_called_once_with()

    harness["collector"].assert_called_once()

    inputs["fault_client"].reset_demo_fault.assert_not_called()
