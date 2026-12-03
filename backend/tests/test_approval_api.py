from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes import approvals
from app.api.routes.approvals import (
    get_approval_service,
    get_review_session,
)
from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.models.remediation_approval import RemediationApproval
from app.remediation.approval_service import (
    ApprovalConflictError,
    ApprovalService,
)
from app.remediation.integrity import compute_review_fingerprint

TOKEN = "a" * 43
REVIEWER_ID = "operator-test"

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
}


@pytest.fixture
def workflow():
    observed_at = datetime.now(UTC)
    incident_id = uuid4()

    investigation = Investigation(
        id=uuid4(),
        incident_id=incident_id,
        model_name="openai/gpt-oss-20b",
        status="completed",
        incident_context={
            "incident_id": str(incident_id),
            "service_name": "demo-api",
            "incident_kind": "elevated_error_rate",
            "severity": "critical",
            "title": "Elevated HTTP error rate",
            "first_observed_at": observed_at.isoformat(),
            "last_observed_at": observed_at.isoformat(),
        },
        report={
            "status": "completed",
            "summary": "Elevated HTTP error rate observed",
            "hypotheses": [
                {
                    "statement": "Application requests are failing",
                    "confidence": "high",
                    "evidence_ids": ["E1"],
                }
            ],
            "recommended_actions": [
                "Inspect current operational metrics",
            ],
            "limitations": [
                "Root cause remains unconfirmed",
            ],
        },
        evidence=[
            {
                "evidence_id": "E1",
                "source": "prometheus",
                "observed_at": observed_at.isoformat(),
                "summary": "error_rate_percent=100%",
            }
        ],
        tool_calls_used=1,
        error_code=None,
        error_stage=None,
        created_at=observed_at,
    )

    attempt = RemediationAttempt(
        id=uuid4(),
        investigation_id=investigation.id,
        model_name="openai/gpt-oss-20b",
        status="planned",
        plan={
            "summary": "Inspect and conditionally recover the sandbox",
            "actions": [
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Investigate the observed failure",
                    "evidence_ids": ["E1"],
                }
                for action in (
                    "check_service_health",
                    "inspect_service_metrics",
                    "reset_demo_fault",
                )
            ],
            "limitations": [
                "Current conditions require verification",
            ],
        },
        abstention=None,
        risk_level="medium",
        changes_state=True,
        requires_approval=True,
        error_code=None,
        created_at=observed_at,
    )

    fingerprint = compute_review_fingerprint(
        attempt=attempt,
        investigation=investigation,
    )

    approval = RemediationApproval(
        id=uuid4(),
        remediation_attempt_id=attempt.id,
        reviewer_id=REVIEWER_ID,
        decision="approved",
        reason="Reviewed the sandbox recovery proposal",
        review_fingerprint=fingerprint,
        fingerprint_version=1,
        decided_at=observed_at,
    )

    return SimpleNamespace(
        attempt=attempt,
        investigation=investigation,
        approval=approval,
        fingerprint=fingerprint,
        review_path=f"/remediation-attempts/{attempt.id}/review",
        approval_path=f"/remediation-attempts/{attempt.id}/approval",
        payload={
            "decision": "approved",
            "reason": "Reviewed the sandbox recovery proposal",
            "review_fingerprint": fingerprint,
        },
    )


@pytest.fixture
def session(workflow):
    database_session = Mock(spec=Session)

    database_session.execute.return_value.one_or_none.return_value = (
        workflow.attempt,
        workflow.investigation,
        None,
    )

    return database_session


@pytest.fixture
def service(workflow):
    approval_service = Mock(spec=ApprovalService)

    approval_service.decide.return_value = workflow.approval.id

    return approval_service


@pytest.fixture
def application(session, service):
    app = create_app(
        settings=Settings(
            environment="testing",
            database_enabled=False,
            redis_enabled=False,
        ),
    )

    app.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=TOKEN,
        reviewer_id=REVIEWER_ID,
        _env_file=None,
    )

    app.dependency_overrides[get_review_session] = lambda: session

    app.dependency_overrides[get_approval_service] = lambda: service

    return app


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client


def make_request(
    client,
    workflow,
    endpoint,
    headers,
):
    if endpoint == "review":
        return client.get(
            workflow.review_path,
            headers=headers,
        )

    return client.post(
        workflow.approval_path,
        headers=headers,
        json=workflow.payload,
    )


def test_retrieve_pending_review(
    client,
    session,
    service,
    workflow,
):
    response = client.get(
        workflow.review_path,
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["attempt"]["id"] == str(workflow.attempt.id)

    assert body["attempt"]["plan"] == (workflow.attempt.plan)

    assert body["attempt"]["risk_level"] == "medium"
    assert body["attempt"]["changes_state"] is True
    assert body["attempt"]["requires_approval"] is True

    assert body["investigation"]["id"] == str(workflow.investigation.id)

    assert body["investigation"]["incident_context"] == (
        workflow.investigation.incident_context
    )

    assert body["investigation"]["report"] == (workflow.investigation.report)

    assert body["investigation"]["evidence"] == (workflow.investigation.evidence)

    assert body["review_fingerprint"] == workflow.fingerprint

    assert body["fingerprint_version"] == 1
    assert body["approval"] is None

    assert body["approval_matches_current_review"] is None

    session.execute.assert_called_once()
    session.commit.assert_not_called()
    session.add.assert_not_called()
    service.decide.assert_not_called()


@pytest.mark.parametrize(
    "decision",
    ["approved", "rejected"],
)
def test_retrieve_existing_human_decision(
    client,
    session,
    workflow,
    decision,
):
    workflow.approval.decision = decision

    session.execute.return_value.one_or_none.return_value = (
        workflow.attempt,
        workflow.investigation,
        workflow.approval,
    )

    response = client.get(
        workflow.review_path,
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()
    approval = body["approval"]

    assert approval["id"] == str(workflow.approval.id)

    assert approval["remediation_attempt_id"] == str(workflow.attempt.id)

    assert approval["decision"] == decision
    assert approval["reviewer_id"] == REVIEWER_ID
    assert approval["reason"] == workflow.approval.reason

    assert approval["review_fingerprint"] == workflow.fingerprint

    assert approval["fingerprint_version"] == 1

    assert (
        datetime.fromisoformat(approval["decided_at"]) == workflow.approval.decided_at
    )

    assert body["approval_matches_current_review"] is True


def test_review_identifies_stale_existing_decision(
    client,
    session,
    workflow,
):
    workflow.attempt.plan = {
        **workflow.attempt.plan,
        "summary": "Modified remediation proposal",
    }

    session.execute.return_value.one_or_none.return_value = (
        workflow.attempt,
        workflow.investigation,
        workflow.approval,
    )

    response = client.get(
        workflow.review_path,
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    current_fingerprint = compute_review_fingerprint(
        attempt=workflow.attempt,
        investigation=workflow.investigation,
    )

    assert current_fingerprint != workflow.fingerprint

    assert body["review_fingerprint"] == current_fingerprint

    assert body["approval"]["review_fingerprint"] == workflow.fingerprint

    assert body["approval"]["decision"] == "approved"

    assert body["approval_matches_current_review"] is False

    session.add.assert_not_called()
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "outcome",
    ["read_only", "abstained", "failed"],
)
def test_review_rejects_ineligible_attempt(
    client,
    workflow,
    outcome,
):
    if outcome == "read_only":
        workflow.attempt.requires_approval = False
        workflow.attempt.changes_state = False
        workflow.attempt.risk_level = "low"

        workflow.attempt.plan = {
            **workflow.attempt.plan,
            "actions": [
                workflow.attempt.plan["actions"][0],
            ],
        }

    else:
        workflow.attempt.status = outcome
        workflow.attempt.plan = None
        workflow.attempt.requires_approval = None

    response = client.get(
        workflow.review_path,
        headers=HEADERS,
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Remediation attempt is not eligible for review",
    }


def test_review_handles_missing_attempt(
    client,
    session,
    workflow,
):
    session.execute.return_value.one_or_none.return_value = None

    response = client.get(
        workflow.review_path,
        headers=HEADERS,
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Remediation attempt not found",
    }


def test_review_handles_missing_plan(
    client,
    workflow,
):
    workflow.attempt.plan = None

    response = client.get(
        workflow.review_path,
        headers=HEADERS,
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Remediation attempt is not eligible for review",
    }


@pytest.mark.parametrize(
    "decision",
    ["approved", "rejected"],
)
def test_record_human_decision(
    client,
    session,
    service,
    workflow,
    decision,
):
    payload = {
        **workflow.payload,
        "decision": decision,
    }

    response = client.post(
        workflow.approval_path,
        headers={
            **HEADERS,
            "X-Reviewer-Id": "spoofed-operator",
        },
        params={
            "reviewer_id": "spoofed-operator",
        },
        json=payload,
    )

    assert response.status_code == 201

    assert response.json() == {
        "approval_id": str(workflow.approval.id),
    }

    service.decide.assert_called_once()

    arguments = service.decide.call_args.kwargs

    assert arguments["attempt_id"] == workflow.attempt.id

    assert arguments["reviewer_id"] == REVIEWER_ID

    assert arguments["request"].model_dump() == payload

    session.execute.assert_not_called()
    session.add.assert_not_called()
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_detail"),
    [
        (
            LookupError("Sensitive missing record information"),
            404,
            "Remediation attempt or investigation not found",
        ),
        (
            ValueError("Sensitive validation information"),
            409,
            "Remediation attempt is not eligible for approval",
        ),
        (
            ApprovalConflictError("Sensitive conflict information"),
            409,
            "Remediation approval conflict",
        ),
    ],
)
def test_approval_service_error_mapping(
    client,
    service,
    workflow,
    error,
    expected_status,
    expected_detail,
):
    service.decide.side_effect = error

    response = client.post(
        workflow.approval_path,
        headers=HEADERS,
        json=workflow.payload,
    )

    assert response.status_code == expected_status

    assert response.json() == {
        "detail": expected_detail,
    }

    assert "Sensitive" not in response.text


@pytest.mark.parametrize(
    "endpoint",
    ["review", "approval"],
)
def test_approval_endpoints_sanitize_database_errors(
    client,
    session,
    service,
    workflow,
    endpoint,
):
    error = SQLAlchemyError("Sensitive database information")

    session.execute.side_effect = error
    service.decide.side_effect = error

    response = make_request(
        client,
        workflow,
        endpoint,
        HEADERS,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Remediation approval data unavailable",
    }

    assert "Sensitive" not in response.text


@pytest.mark.parametrize(
    "override",
    [
        {"decision": "pending"},
        {"reason": ""},
        {"review_fingerprint": "invalid"},
        {"reviewer_id": "spoofed-operator"},
        {"requires_approval": False},
    ],
)
def test_approval_rejects_invalid_request(
    client,
    service,
    workflow,
    override,
):
    response = client.post(
        workflow.approval_path,
        headers=HEADERS,
        json={
            **workflow.payload,
            **override,
        },
    )

    assert response.status_code == 422

    service.decide.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["review", "approval"],
)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer incorrect-token"},
    ],
)
def test_approval_endpoints_require_authentication(
    client,
    session,
    service,
    workflow,
    endpoint,
    headers,
):
    response = make_request(
        client,
        workflow,
        endpoint,
        headers,
    )

    assert response.status_code == 401

    assert response.headers["www-authenticate"] == "Bearer"

    session.execute.assert_not_called()
    service.decide.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["review", "approval"],
)
def test_approval_endpoints_handle_disabled_database(
    application,
    workflow,
    endpoint,
):
    application.dependency_overrides.pop(get_review_session)

    application.dependency_overrides.pop(get_approval_service)

    with TestClient(application) as client:
        response = make_request(
            client,
            workflow,
            endpoint,
            HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Remediation approval data unavailable",
    }


@pytest.mark.parametrize(
    "endpoint",
    ["review", "approval"],
)
def test_approval_endpoints_reject_invalid_uuid(
    client,
    session,
    service,
    workflow,
    endpoint,
):
    if endpoint == "review":
        response = client.get(
            "/remediation-attempts/invalid-uuid/review",
            headers=HEADERS,
        )

    else:
        response = client.post(
            "/remediation-attempts/invalid-uuid/approval",
            headers=HEADERS,
            json=workflow.payload,
        )

    assert response.status_code == 422

    session.execute.assert_not_called()
    service.decide.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["review", "approval"],
)
def test_approval_endpoints_fail_closed(
    application,
    session,
    service,
    workflow,
    endpoint,
):
    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=None,
        reviewer_id=None,
        _env_file=None,
    )

    with TestClient(application) as client:
        response = make_request(
            client,
            workflow,
            endpoint,
            HEADERS,
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    session.execute.assert_not_called()
    service.decide.assert_not_called()


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 200),
        ("database_error", 503),
    ],
)
def test_review_session_lifecycle(
    application,
    session,
    workflow,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_review_session)

    factory = Mock(return_value=session)

    if outcome == "database_error":
        session.execute.side_effect = SQLAlchemyError("Sensitive database failure")

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.get(
            workflow.review_path,
            headers=HEADERS,
        )

    assert response.status_code == expected_status

    factory.assert_called_once()
    session.close.assert_called_once()
    session.commit.assert_not_called()

    if outcome == "database_error":
        session.rollback.assert_called_once()

        assert response.json() == {
            "detail": "Remediation approval data unavailable",
        }

    else:
        session.rollback.assert_not_called()

        assert response.headers["cache-control"] == ("no-store")


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        ("success", 201),
        ("conflict", 409),
        ("unauthorized", 401),
        ("invalid_uuid", 422),
    ],
)
def test_approval_service_dependency_wiring(
    application,
    service,
    workflow,
    monkeypatch,
    outcome,
    expected_status,
):
    application.dependency_overrides.pop(get_approval_service)

    factory = Mock()

    service_constructor = Mock(return_value=service)

    monkeypatch.setattr(
        approvals,
        "ApprovalService",
        service_constructor,
    )

    headers = HEADERS

    path = workflow.approval_path

    if outcome == "conflict":
        service.decide.side_effect = ApprovalConflictError(
            "Review fingerprint mismatch"
        )

    elif outcome == "unauthorized":
        headers = {}

    elif outcome == "invalid_uuid":
        path = "/remediation-attempts/invalid-uuid/approval"

    with TestClient(application) as client:
        application.state.session_factory = factory

        response = client.post(
            path,
            headers=headers,
            json=workflow.payload,
        )

    assert response.status_code == expected_status

    if outcome in (
        "unauthorized",
        "invalid_uuid",
    ):
        service_constructor.assert_not_called()
        service.decide.assert_not_called()

        return

    service_constructor.assert_called_once_with(
        session_factory=factory,
    )

    service.decide.assert_called_once()

    arguments = service.decide.call_args.kwargs

    assert arguments["attempt_id"] == workflow.attempt.id

    assert arguments["reviewer_id"] == REVIEWER_ID

    assert arguments["request"].model_dump() == workflow.payload

    if outcome == "conflict":
        assert response.json() == {
            "detail": "Remediation approval conflict",
        }

    else:
        assert response.json() == {
            "approval_id": str(workflow.approval.id),
        }


def test_review_detects_fingerprint_version_mismatch(
    client,
    session,
    workflow,
):
    workflow.approval.fingerprint_version = 2

    session.execute.return_value.one_or_none.return_value = (
        workflow.attempt,
        workflow.investigation,
        workflow.approval,
    )

    response = client.get(
        workflow.review_path,
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["fingerprint_version"] == 1

    assert body["approval"]["fingerprint_version"] == 2

    assert body["review_fingerprint"] == body["approval"]["review_fingerprint"]

    assert body["approval_matches_current_review"] is False

    session.add.assert_not_called()
    session.commit.assert_not_called()
