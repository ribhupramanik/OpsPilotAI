from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agents.graph import InvestigationAgent
from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
)
from app.agents.service import InvestigationService
from app.api.routes import investigations as investigation_routes
from app.models import Incident, Investigation
from app.remediation.fault_binding import (
    capture_fault_state,
    select_stable_fault,
)
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
    FaultStateError,
)
from app.remediation.fault_config import FaultCaptureSettings

OBSERVED_AT = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)


@pytest.fixture
def incident_context():
    return IncidentContext(
        incident_id=uuid4(),
        service_name="demo-api",
        incident_kind="elevated_error_rate",
        severity="critical",
        title="Sandbox operational failure",
        first_observed_at=OBSERVED_AT,
        last_observed_at=(OBSERVED_AT + timedelta(seconds=30)),
    )


@pytest.fixture
def fault_state():
    return FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="dependency_failure",
        changed_at=(OBSERVED_AT - timedelta(minutes=2)),
    )


@pytest.fixture
def fault_client(fault_state):
    client = Mock(spec=FaultControlClient)

    client.get_state.return_value = fault_state

    return client


def test_capture_fault_state_returns_validated_snapshot(
    fault_client,
    fault_state,
):
    result = capture_fault_state(
        fault_client=fault_client,
    )

    assert isinstance(result, FaultState)
    assert result == fault_state

    fault_client.get_state.assert_called_once_with()

    fault_client.reset_demo_fault.assert_not_called()


def test_capture_fault_state_without_configured_client():
    result = capture_fault_state(
        fault_client=None,
    )

    assert result is None


@pytest.mark.parametrize(
    "error_code",
    [
        "fault_state_request_failed",
        "fault_state_http_error",
        "invalid_fault_state",
    ],
)
def test_capture_fault_state_handles_unavailable_snapshot(
    fault_client,
    error_code,
):
    fault_client.get_state.side_effect = FaultStateError(
        error_code,
    )

    result = capture_fault_state(
        fault_client=fault_client,
    )

    assert result is None

    fault_client.get_state.assert_called_once_with()

    fault_client.reset_demo_fault.assert_not_called()


def test_capture_fault_state_revalidates_snapshot(
    fault_client,
    fault_state,
):
    fault_client.get_state.return_value = fault_state.model_copy(
        update={"generation": True},
    )

    result = capture_fault_state(
        fault_client=fault_client,
    )

    assert result is None

    fault_client.reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    ("mode", "incident_kind"),
    [
        ("error_rate", "elevated_error_rate"),
        ("dependency_failure", "elevated_error_rate"),
        ("high_latency", "high_latency"),
    ],
)
def test_select_stable_fault_accepts_compatible_episode(
    incident_context,
    fault_state,
    mode,
    incident_kind,
):
    context = incident_context.model_copy(
        update={"incident_kind": incident_kind},
    )

    before = fault_state.model_copy(
        update={"mode": mode},
    )

    after = FaultState.model_validate(
        before.model_dump(),
    )

    result = select_stable_fault(
        context=context,
        before=before,
        after=after,
    )

    assert isinstance(result, FaultState)
    assert result == before

    assert context.fault_state is None


@pytest.mark.parametrize(
    "missing_snapshot",
    ["before", "after", "both"],
)
def test_select_stable_fault_rejects_missing_snapshots(
    incident_context,
    fault_state,
    missing_snapshot,
):
    before = None if missing_snapshot in ("before", "both") else fault_state

    after = None if missing_snapshot in ("after", "both") else fault_state

    result = select_stable_fault(
        context=incident_context,
        before=before,
        after=after,
    )

    assert result is None


@pytest.mark.parametrize(
    "changed_field",
    [
        "instance_id",
        "generation",
        "mode",
        "changed_at",
    ],
)
def test_select_stable_fault_rejects_changed_episode(
    incident_context,
    fault_state,
    changed_field,
):
    updated_values = {
        "instance_id": uuid4(),
        "generation": fault_state.generation + 1,
        "mode": "error_rate",
        "changed_at": (fault_state.changed_at + timedelta(seconds=1)),
    }

    after = fault_state.model_copy(
        update={
            changed_field: updated_values[changed_field],
        },
    )

    result = select_stable_fault(
        context=incident_context,
        before=fault_state,
        after=after,
    )

    assert result is None


@pytest.mark.parametrize(
    "scenario",
    [
        "normal_service",
        "incompatible_incident",
        "newer_fault",
        "unsupported_service",
        "invalid_snapshot",
    ],
)
def test_select_stable_fault_rejects_ineligible_episode(
    incident_context,
    fault_state,
    scenario,
):
    context = incident_context
    before = fault_state
    after = fault_state

    if scenario == "normal_service":
        before = fault_state.model_copy(
            update={"mode": "normal"},
        )

        after = before

    elif scenario == "incompatible_incident":
        context = incident_context.model_copy(
            update={"incident_kind": "high_latency"},
        )

    elif scenario == "newer_fault":
        before = fault_state.model_copy(
            update={
                "changed_at": (OBSERVED_AT + timedelta(seconds=1)),
            },
        )

        after = before

    elif scenario == "unsupported_service":
        context = incident_context.model_copy(
            update={"service_name": "production-api"},
        )

    else:
        after = fault_state.model_copy(
            update={"generation": True},
        )

    result = select_stable_fault(
        context=context,
        before=before,
        after=after,
    )

    assert result is None


def test_select_stable_fault_does_not_trust_existing_binding(
    incident_context,
    fault_state,
):
    context = incident_context.model_copy(
        update={"fault_state": fault_state},
    )

    result = select_stable_fault(
        context=context,
        before=None,
        after=None,
    )

    assert result is None


@pytest.mark.parametrize(
    "scenario",
    [
        "stable",
        "changed",
        "before_unavailable",
        "after_unavailable",
        "disabled",
        "insufficient_evidence",
        "unsupported_service",
        "mismatched_context",
    ],
)
def test_investigation_service_persists_trusted_binding(
    incident_context,
    fault_state,
    fault_client,
    scenario,
):
    context = incident_context

    if scenario == "unsupported_service":
        context = context.model_copy(
            update={"service_name": "production-api"},
        )

    incident = Incident(
        id=context.incident_id,
        title=context.title,
        description="Synthetic operational incident",
        service_name=context.service_name,
        severity=context.severity,
        status="open",
        incident_kind=context.incident_kind,
        first_observed_at=context.first_observed_at,
        last_observed_at=context.last_observed_at,
    )

    read_session = Mock(spec=Session)
    write_session = Mock(spec=Session)

    read_session.get.return_value = incident

    factory = Mock(
        side_effect=[
            read_session,
            write_session,
        ]
    )

    snapshots = [fault_state, fault_state]

    if scenario == "changed":
        snapshots[1] = fault_state.model_copy(
            update={
                "generation": fault_state.generation + 1,
            },
        )

    elif scenario == "before_unavailable":
        snapshots[0] = FaultStateError(
            "fault_state_request_failed",
        )

    elif scenario == "after_unavailable":
        snapshots[1] = FaultStateError(
            "fault_state_request_failed",
        )

    events = []

    def get_state():
        events.append("capture")

        read_session.close.assert_called_once()
        assert factory.call_count == 1

        snapshot = snapshots.pop(0)

        if isinstance(snapshot, FaultStateError):
            raise snapshot

        return snapshot

    fault_client.get_state.side_effect = get_state

    agent = Mock(spec=InvestigationAgent)

    def investigate(received_context):
        events.append("investigate")

        read_session.close.assert_called_once()

        assert factory.call_count == 1
        assert received_context == context
        assert received_context.fault_state is None

        insufficient = scenario == "insufficient_evidence"

        status = "insufficient_evidence" if insufficient else "completed"

        report = InvestigationReport(
            status=status,
            summary="Synthetic investigation",
            hypotheses=(
                []
                if insufficient
                else [
                    {
                        "statement": "Dependency failure is possible",
                        "confidence": "high",
                        "evidence_ids": ["E1"],
                    }
                ]
            ),
            recommended_actions=[
                "Inspect operational evidence",
            ],
            limitations=[
                "Recovery requires independent verification",
            ],
        )

        evidence = (
            []
            if insufficient
            else [
                EvidenceRecord(
                    evidence_id="E1",
                    source="prometheus",
                    observed_at=context.last_observed_at,
                    summary="error_rate_percent=100%",
                )
            ]
        )

        returned_context = received_context

        if scenario == "mismatched_context":
            returned_context = received_context.model_copy(
                update={"incident_id": uuid4()},
            )

        return {
            "status": status,
            "incident_context": returned_context,
            "report": report,
            "evidence": evidence,
            "tool_calls_used": 1,
        }

    agent.investigate.side_effect = investigate

    service = InvestigationService(
        agent=agent,
        session_factory=factory,
        model_name="openai/gpt-oss-20b",
        fault_client=(None if scenario == "disabled" else fault_client),
    )

    if scenario == "mismatched_context":
        with pytest.raises(
            ValueError,
            match="Invalid investigation result",
        ):
            service.run(incident.id)

        assert factory.call_count == 1

        write_session.add.assert_not_called()
        write_session.commit.assert_not_called()

        fault_client.reset_demo_fault.assert_not_called()

        return

    investigation_id = service.run(incident.id)

    assert factory.call_count == 2

    write_session.add.assert_called_once()
    write_session.commit.assert_called_once()
    write_session.close.assert_called_once()

    persisted = write_session.add.call_args.args[0]

    assert isinstance(persisted, Investigation)

    assert persisted.id == investigation_id

    assert persisted.incident_id == incident.id

    assert persisted.status == (
        "insufficient_evidence" if scenario == "insufficient_evidence" else "completed"
    )

    if scenario == "stable":
        assert persisted.incident_context["fault_state"] == (
            fault_state.model_dump(mode="json")
        )

    else:
        assert "fault_state" not in (persisted.incident_context)

    if scenario in (
        "disabled",
        "unsupported_service",
    ):
        assert events == ["investigate"]

        fault_client.get_state.assert_not_called()

    else:
        assert events == [
            "capture",
            "investigate",
            "capture",
        ]

        assert fault_client.get_state.call_count == 2

    fault_client.reset_demo_fault.assert_not_called()


@pytest.mark.parametrize(
    "token",
    [None, "synthetic-fault-token"],
)
def test_fault_capture_settings_accepts_optional_token(
    token,
):
    settings = FaultCaptureSettings(
        fault_token=token,
        _env_file=None,
    )

    if token is None:
        assert settings.fault_token is None

    else:
        assert settings.fault_token.get_secret_value() == token

        assert token not in str(settings)


@pytest.mark.parametrize(
    "token",
    [
        "   ",
        " token ",
        "token\n",
    ],
)
def test_fault_capture_settings_rejects_invalid_token(
    token,
):
    with pytest.raises(
        ValidationError,
        match="Invalid fault control token",
    ):
        FaultCaptureSettings(
            fault_token=token,
            _env_file=None,
        )


def test_fault_capture_settings_reads_environment(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_DEMO_FAULT_TOKEN",
        "synthetic-environment-token",
    )

    settings = FaultCaptureSettings(
        _env_file=None,
    )

    assert settings.fault_token.get_secret_value() == "synthetic-environment-token"


@pytest.mark.parametrize(
    "configured",
    [True, False],
)
def test_investigation_dependency_configures_fault_capture(
    monkeypatch,
    fault_state,
    configured,
):
    token = "synthetic-fault-token" if configured else None

    settings = FaultCaptureSettings(
        fault_token=token,
        _env_file=None,
    )

    factory = Mock()

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                session_factory=factory,
            ),
        ),
    )

    monkeypatch.setattr(
        investigation_routes,
        "LLMSettings",
        lambda: SimpleNamespace(
            model="openai/gpt-oss-20b",
        ),
    )

    monkeypatch.setattr(
        investigation_routes,
        "MonitoringSettings",
        lambda: SimpleNamespace(
            http_timeout_seconds=5,
        ),
    )

    monkeypatch.setattr(
        investigation_routes,
        "FaultCaptureSettings",
        lambda: settings,
    )

    monkeypatch.setattr(
        investigation_routes,
        "create_llm",
        Mock(),
    )

    monkeypatch.setattr(
        investigation_routes,
        "InvestigationAgent",
        Mock(),
    )

    service_constructor = Mock()

    monkeypatch.setattr(
        investigation_routes,
        "InvestigationService",
        service_constructor,
    )

    clients = []
    requests = []

    def handler(http_request):
        requests.append(http_request)

        return httpx.Response(
            200,
            json=fault_state.model_dump(mode="json"),
        )

    def create_http_client(**kwargs):
        client = httpx.Client(
            **kwargs,
            transport=httpx.MockTransport(handler),
        )

        clients.append(client)

        return client

    monkeypatch.setattr(
        investigation_routes,
        "HTTPClient",
        create_http_client,
    )

    dependency = investigation_routes.get_investigation_service(
        request,
        uuid4(),
    )

    try:
        service = next(dependency)

        assert service is service_constructor.return_value

        arguments = service_constructor.call_args.kwargs

        assert arguments["session_factory"] is factory

        fault_client = arguments["fault_client"]

        assert len(clients) == (3 if configured else 2)

        if configured:
            assert isinstance(
                fault_client,
                FaultControlClient,
            )

            assert fault_client.get_state() == fault_state

            assert len(requests) == 1

            assert str(requests[0].url) == (
                "http://127.0.0.1:8002/internal/faults/state"
            )

            assert requests[0].headers["X-Demo-Fault-Token"] == token

        else:
            assert fault_client is None
            assert requests == []

    finally:
        dependency.close()

    assert all(client.is_closed for client in clients)
