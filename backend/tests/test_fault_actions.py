import json
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest

from app.agents.tools import InvestigationTools
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient
from app.remediation import action_dispatcher
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
    FaultStateError,
)
from app.remediation.recovery_evidence import RecoveryEvidence
from app.remediation.reset_evidence import ResetEvidence
from app.remediation.schemas import RemediationAction

BASE_URL = "http://127.0.0.1:8002"
FAULT_TOKEN = "synthetic-fault-control-token"

EVALUATION_TIME = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)

INSTANCE_ID = "12345678-1234-4234-8234-123456789abc"

OTHER_INSTANCE_ID = "87654321-4321-4321-8321-cba987654321"


@pytest.fixture
def fault_state():
    return FaultState.model_validate(
        {
            "instance_id": INSTANCE_ID,
            "generation": 7,
            "mode": "dependency_failure",
            "changed_at": "2026-12-04T05:59:00Z",
        }
    )


@pytest.fixture
def recovered_state(fault_state):
    return FaultState.model_validate(
        {
            **fault_state.model_dump(mode="json"),
            "generation": 8,
            "mode": "normal",
            "changed_at": "2026-12-04T06:00:00Z",
        }
    )


@pytest.fixture
def make_fault_client():
    with ExitStack() as stack:

        def make(handler, token=FAULT_TOKEN):
            demo_http = stack.enter_context(
                httpx.Client(
                    base_url=BASE_URL,
                    transport=httpx.MockTransport(handler),
                    follow_redirects=True,
                    trust_env=False,
                )
            )

            return FaultControlClient(
                demo_http=demo_http,
                fault_token=token,
            )

        yield make


def test_get_fault_state_returns_validated_snapshot(
    make_fault_client,
    fault_state,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            200,
            json=fault_state.model_dump(mode="json"),
        )

    client = make_fault_client(handler)

    result = client.get_state()

    assert result == fault_state
    assert isinstance(result, FaultState)

    assert len(requests) == 1

    request = requests[0]

    assert request.method == "GET"

    assert str(request.url) == (f"{BASE_URL}/internal/faults/state")

    assert request.headers["X-Demo-Fault-Token"] == FAULT_TOKEN

    assert request.content == b""


@pytest.mark.parametrize(
    "status_code",
    [302, 403, 404, 500],
)
def test_get_fault_state_rejects_http_errors(
    make_fault_client,
    status_code,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            status_code,
            headers={
                "Location": "https://example.com/redirect",
            },
            text="Sensitive internal response",
        )

    client = make_fault_client(handler)

    with pytest.raises(FaultStateError) as captured:
        client.get_state()

    assert captured.value.code == "fault_state_http_error"

    assert len(requests) == 1

    assert "Sensitive" not in str(captured.value)
    assert FAULT_TOKEN not in str(captured.value)


def test_get_fault_state_handles_transport_failure(
    make_fault_client,
):
    def handler(request):
        raise httpx.ReadTimeout(
            "Sensitive connection information",
            request=request,
        )

    client = make_fault_client(handler)

    with pytest.raises(FaultStateError) as captured:
        client.get_state()

    assert captured.value.code == "fault_state_request_failed"

    assert "Sensitive" not in str(captured.value)


@pytest.mark.parametrize(
    "overrides",
    [
        {"generation": True},
        {"generation": -1},
        {"mode": "unknown"},
        {"instance_id": "invalid-uuid"},
        {"changed_at": "2026-12-04T06:00:00"},
        {"secret": "Sensitive internal information"},
        None,
    ],
)
def test_get_fault_state_rejects_invalid_response(
    make_fault_client,
    fault_state,
    overrides,
):
    def handler(request):
        if overrides is None:
            return httpx.Response(
                200,
                content=b"invalid-json",
            )

        return httpx.Response(
            200,
            json={
                **fault_state.model_dump(mode="json"),
                **overrides,
            },
        )

    client = make_fault_client(handler)

    with pytest.raises(FaultStateError) as captured:
        client.get_state()

    assert captured.value.code == "invalid_fault_state"

    assert "Sensitive" not in str(captured.value)
    assert FAULT_TOKEN not in str(captured.value)


def test_reset_demo_fault_returns_valid_acknowledgement(
    make_fault_client,
    fault_state,
    recovered_state,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            200,
            json=recovered_state.model_dump(mode="json"),
        )

    client = make_fault_client(handler)

    result = client.reset_demo_fault(
        expected_state=fault_state,
    )

    assert result == {
        "action": "reset_demo_fault",
        "status": "succeeded",
        "details": {
            "service_name": "demo-api",
            "before": fault_state.model_dump(mode="json"),
            "after": recovered_state.model_dump(mode="json"),
        },
    }

    assert len(requests) == 1

    request = requests[0]

    assert request.method == "POST"

    assert str(request.url) == (f"{BASE_URL}/internal/faults/reset")

    assert request.headers["X-Demo-Fault-Token"] == FAULT_TOKEN

    assert json.loads(request.content) == {
        "instance_id": INSTANCE_ID,
        "generation": 7,
    }

    assert FAULT_TOKEN not in str(result)


@pytest.mark.parametrize(
    ("status_code", "expected_status", "error_code"),
    [
        (409, "blocked", "fault_state_changed"),
        (403, "failed", "reset_rejected"),
        (404, "failed", "reset_rejected"),
        (422, "failed", "reset_rejected"),
        (500, "indeterminate", "reset_outcome_unknown"),
        (302, "indeterminate", "reset_outcome_unknown"),
        (204, "indeterminate", "reset_outcome_unknown"),
    ],
)
def test_reset_demo_fault_classifies_http_outcomes(
    make_fault_client,
    fault_state,
    status_code,
    expected_status,
    error_code,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            status_code,
            headers={
                "Location": "https://example.com/redirect",
            },
            text="Sensitive internal service information",
        )

    client = make_fault_client(handler)

    result = client.reset_demo_fault(
        expected_state=fault_state,
    )

    assert result["action"] == "reset_demo_fault"
    assert result["status"] == expected_status
    assert result["error_code"] == error_code

    assert result["details"]["before"] == (fault_state.model_dump(mode="json"))

    assert result["details"]["http_status"] == status_code

    assert "after" not in result["details"]

    assert len(requests) == 1

    assert "Sensitive" not in str(result)
    assert FAULT_TOKEN not in str(result)


@pytest.mark.parametrize(
    "error_type",
    [
        httpx.ConnectError,
        httpx.ReadTimeout,
        httpx.RemoteProtocolError,
    ],
)
def test_reset_demo_fault_never_retries_transport_failure(
    make_fault_client,
    fault_state,
    error_type,
):
    requests = []

    def handler(request):
        requests.append(request)

        raise error_type(
            "Sensitive network failure",
            request=request,
        )

    client = make_fault_client(handler)

    result = client.reset_demo_fault(
        expected_state=fault_state,
    )

    assert result["status"] == "indeterminate"

    assert result["error_code"] == ("reset_outcome_unknown")

    assert len(requests) == 1

    assert "after" not in result["details"]

    assert "Sensitive" not in str(result)
    assert FAULT_TOKEN not in str(result)


@pytest.mark.parametrize(
    "overrides",
    [
        {"instance_id": OTHER_INSTANCE_ID},
        {"generation": 9},
        {"mode": "high_latency"},
        {"changed_at": "2026-12-04T05:58:00Z"},
        None,
    ],
)
def test_reset_demo_fault_rejects_invalid_acknowledgement(
    make_fault_client,
    fault_state,
    recovered_state,
    overrides,
):
    requests = []

    def handler(request):
        requests.append(request)

        if overrides is None:
            return httpx.Response(
                200,
                content=b"invalid-json",
            )

        return httpx.Response(
            200,
            json={
                **recovered_state.model_dump(mode="json"),
                **overrides,
            },
        )

    client = make_fault_client(handler)

    result = client.reset_demo_fault(
        expected_state=fault_state,
    )

    assert result["status"] == "indeterminate"

    assert result["error_code"] == ("invalid_reset_acknowledgement")

    assert "after" not in result["details"]

    assert len(requests) == 1


def test_reset_demo_fault_skips_already_normal_service(
    make_fault_client,
    recovered_state,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(200)

    client = make_fault_client(handler)

    result = client.reset_demo_fault(
        expected_state=recovered_state,
    )

    assert result["status"] == "blocked"

    assert result["error_code"] == "fault_already_normal"

    assert requests == []


@pytest.mark.parametrize(
    "token",
    [None, "", "   "],
)
def test_fault_client_rejects_missing_credentials(
    make_fault_client,
    token,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(200)

    with pytest.raises(
        ValueError,
        match="Invalid fault control token",
    ):
        make_fault_client(handler, token=token)

    assert requests == []


@pytest.fixture
def dispatcher_dependencies():
    return {
        "demo_http": Mock(spec=httpx.Client),
        "metrics_collector": Mock(spec=MetricsCollector),
        "investigation_tools": Mock(spec=InvestigationTools),
        "fault_client": Mock(spec=FaultControlClient),
        "prometheus_client": Mock(spec=PrometheusClient),
    }


@pytest.fixture
def dispatcher(dispatcher_dependencies):
    return ActionDispatcher(**dispatcher_dependencies)


def make_action(action):
    return RemediationAction(
        action=action,
        target_service="demo-api",
        reason="Inspect and recover the sandbox",
        evidence_ids=["E1"],
    )


@pytest.mark.parametrize(
    ("action", "dependency"),
    [
        ("check_service_health", "demo_http"),
        ("inspect_service_metrics", "metrics_collector"),
        ("inspect_service_logs", "investigation_tools"),
    ],
)
def test_dispatcher_routes_diagnostic_actions(
    monkeypatch,
    dispatcher,
    dispatcher_dependencies,
    action,
    dependency,
):
    handlers = {
        name: Mock(
            return_value={
                "action": name,
                "status": "succeeded",
            }
        )
        for name in (
            "check_service_health",
            "inspect_service_metrics",
            "inspect_service_logs",
        )
    }

    for name, handler in handlers.items():
        monkeypatch.setattr(
            action_dispatcher,
            name,
            handler,
        )

    result = dispatcher.execute(
        make_action(action),
        evaluation_time=EVALUATION_TIME,
    )

    assert result == {
        "action": action,
        "status": "succeeded",
    }

    expected_arguments = {
        dependency: dispatcher_dependencies[dependency],
        "target_service": "demo-api",
    }

    if action != "check_service_health":
        expected_arguments["evaluation_time"] = EVALUATION_TIME

    handlers[action].assert_called_once_with(**expected_arguments)

    for name, handler in handlers.items():
        if name != action:
            handler.assert_not_called()

    dispatcher_dependencies["fault_client"].reset_demo_fault.assert_not_called()


def test_dispatcher_blocks_reset_without_fault_context(
    dispatcher,
    dispatcher_dependencies,
):
    result = dispatcher.execute(
        make_action("reset_demo_fault"),
        evaluation_time=EVALUATION_TIME,
    )

    assert result["action"] == "reset_demo_fault"
    assert result["status"] == "blocked"

    assert result["error_code"] == "reset_context_required"

    dispatcher_dependencies["fault_client"].reset_demo_fault.assert_not_called()


def test_dispatcher_routes_conditional_reset(
    dispatcher,
    dispatcher_dependencies,
    fault_state,
):
    fault_client = dispatcher_dependencies["fault_client"]

    expected = {
        "action": "reset_demo_fault",
        "status": "succeeded",
    }

    fault_client.reset_demo_fault.return_value = expected

    result = dispatcher.execute(
        make_action("reset_demo_fault"),
        evaluation_time=EVALUATION_TIME,
        expected_fault=fault_state,
    )

    assert result == expected

    fault_client.reset_demo_fault.assert_called_once_with(
        expected_state=fault_state,
    )

    fault_client.get_state.assert_not_called()


@pytest.mark.parametrize(
    "overrides",
    [
        {"action": "execute_shell_command"},
        {"target_service": "production-api"},
    ],
)
def test_dispatcher_rejects_tampered_action(
    dispatcher,
    dispatcher_dependencies,
    overrides,
):
    action = make_action("check_service_health").model_copy(
        update=overrides,
    )

    with pytest.raises(ValueError):
        dispatcher.execute(
            action,
            evaluation_time=EVALUATION_TIME,
        )

    dispatcher_dependencies["demo_http"].get.assert_not_called()

    dispatcher_dependencies["metrics_collector"].collect.assert_not_called()

    dispatcher_dependencies["investigation_tools"].get_logs_at.assert_not_called()

    dispatcher_dependencies["fault_client"].reset_demo_fault.assert_not_called()


def test_dispatcher_get_fault_state_delegates_to_fault_client(
    dispatcher,
    dispatcher_dependencies,
    fault_state,
):
    fault_client = dispatcher_dependencies["fault_client"]
    fault_client.get_state.return_value = fault_state

    result = dispatcher.get_fault_state()

    assert result == fault_state

    fault_client.get_state.assert_called_once_with()
    fault_client.reset_demo_fault.assert_not_called()


def test_dispatcher_get_fault_state_preserves_client_error(
    dispatcher,
    dispatcher_dependencies,
):
    fault_client = dispatcher_dependencies["fault_client"]

    fault_client.get_state.side_effect = FaultStateError(
        "fault_state_request_failed",
    )

    with pytest.raises(FaultStateError) as captured:
        dispatcher.get_fault_state()

    assert captured.value.code == "fault_state_request_failed"

    fault_client.get_state.assert_called_once_with()
    fault_client.reset_demo_fault.assert_not_called()


def test_dispatcher_collect_reset_evidence_delegates_to_collector(
    monkeypatch,
    dispatcher,
    dispatcher_dependencies,
    fault_state,
):
    evidence = Mock(spec=ResetEvidence)

    collector = Mock(return_value=evidence)

    monkeypatch.setattr(
        action_dispatcher,
        "collect_reset_evidence",
        collector,
    )

    result = dispatcher.collect_reset_evidence(
        authorized_fault=fault_state,
        evaluation_time=EVALUATION_TIME,
    )

    assert result is evidence

    collector.assert_called_once_with(
        authorized_fault=fault_state,
        metrics_collector=dispatcher_dependencies["metrics_collector"],
        prometheus_client=dispatcher_dependencies["prometheus_client"],
        evaluation_time=EVALUATION_TIME,
    )

    dispatcher_dependencies["fault_client"].reset_demo_fault.assert_not_called()


def test_dispatcher_collect_reset_evidence_preserves_safety_error(
    monkeypatch,
    dispatcher,
    dispatcher_dependencies,
    fault_state,
):
    collector = Mock(
        side_effect=ExecutionSafetyError("scrape_not_fresh"),
    )

    monkeypatch.setattr(
        action_dispatcher,
        "collect_reset_evidence",
        collector,
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        dispatcher.collect_reset_evidence(
            authorized_fault=fault_state,
            evaluation_time=EVALUATION_TIME,
        )

    assert captured.value.code == "scrape_not_fresh"

    collector.assert_called_once_with(
        authorized_fault=fault_state,
        metrics_collector=dispatcher_dependencies["metrics_collector"],
        prometheus_client=dispatcher_dependencies["prometheus_client"],
        evaluation_time=EVALUATION_TIME,
    )

    dispatcher_dependencies["fault_client"].reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    "error_code",
    [
        None,
        "recovery_window_incomplete",
        "recovery_fault_state_changed",
        "recovery_health_check_failed",
        "recovery_evidence_expired",
    ],
)
def test_dispatcher_verify_recovery_delegates_to_verifier(
    monkeypatch,
    dispatcher,
    dispatcher_dependencies,
    fault_state,
    recovered_state,
    error_code,
):
    reset_evidence = ResetEvidence(
        fault=fault_state,
        evaluation_time=EVALUATION_TIME - timedelta(seconds=1),
        scraped_at=EVALUATION_TIME - timedelta(seconds=5),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=100.0,
        p95_latency_seconds=0.12,
    )

    acknowledgement_received_at = EVALUATION_TIME + timedelta(seconds=1)

    verification_time = acknowledgement_received_at + timedelta(seconds=75)

    clock = Mock(return_value=verification_time)

    recovery_evidence = RecoveryEvidence(
        fault=recovered_state,
        evaluation_time=verification_time,
        scraped_at=verification_time - timedelta(seconds=5),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        health_endpoint_ok=True,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=0.0,
        p95_latency_seconds=0.12,
    )

    verifier = Mock(return_value=recovery_evidence)

    if error_code is not None:
        verifier.side_effect = ExecutionSafetyError(
            error_code,
        )

    monkeypatch.setattr(
        action_dispatcher,
        "verify_recovery",
        verifier,
        raising=False,
    )

    arguments = {
        "reset_evidence": reset_evidence,
        "acknowledged_fault": recovered_state,
        "acknowledgement_received_at": acknowledgement_received_at,
        "clock": clock,
    }

    if error_code is None:
        result = dispatcher.verify_recovery(**arguments)

        assert result is recovery_evidence

    else:
        with pytest.raises(ExecutionSafetyError) as captured:
            dispatcher.verify_recovery(**arguments)

        assert captured.value.code == error_code

    verifier.assert_called_once_with(
        **arguments,
        fault_client=dispatcher_dependencies["fault_client"],
        demo_http=dispatcher_dependencies["demo_http"],
        prometheus_client=dispatcher_dependencies["prometheus_client"],
    )

    dispatcher_dependencies["fault_client"].reset_demo_fault.assert_not_called()

    dispatcher_dependencies["fault_client"].get_state.assert_not_called()

    dispatcher_dependencies["demo_http"].get.assert_not_called()

    dispatcher_dependencies["demo_http"].post.assert_not_called()

    dispatcher_dependencies["prometheus_client"].query_instant.assert_not_called()

    dispatcher_dependencies["metrics_collector"].collect.assert_not_called()

    dispatcher_dependencies["investigation_tools"].get_logs_at.assert_not_called()

    clock.assert_not_called()
