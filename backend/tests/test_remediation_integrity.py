import re
from uuid import uuid4

import pytest

from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.remediation.integrity import compute_review_fingerprint


@pytest.fixture
def records():
    incident_id = uuid4()
    investigation_id = uuid4()

    observed_at = "2026-12-02T14:36:00+00:00"

    investigation = Investigation(
        id=investigation_id,
        incident_id=incident_id,
        model_name="openai/gpt-oss-20b",
        incident_context={
            "incident_id": str(incident_id),
            "service_name": "demo-api",
            "incident_kind": "elevated_error_rate",
            "severity": "critical",
            "title": "Elevated HTTP error rate",
            "first_observed_at": observed_at,
            "last_observed_at": observed_at,
        },
        status="completed",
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
                "observed_at": observed_at,
                "summary": "error_rate_percent=100%",
            }
        ],
        tool_calls_used=1,
    )

    attempt = RemediationAttempt(
        id=uuid4(),
        investigation_id=investigation_id,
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
        risk_level="medium",
        changes_state=True,
        requires_approval=True,
    )

    return attempt, investigation


def fingerprint(records):
    attempt, investigation = records

    return compute_review_fingerprint(
        attempt=attempt,
        investigation=investigation,
    )


def test_fingerprint_is_valid_sha256(records):
    result = fingerprint(records)

    assert re.fullmatch(r"[0-9a-f]{64}", result)


def test_fingerprint_is_deterministic(records):
    assert fingerprint(records) == fingerprint(records)


def test_fingerprint_ignores_json_object_key_order(records):
    attempt, investigation = records

    original = fingerprint(records)

    attempt.plan = dict(reversed(list(attempt.plan.items())))

    investigation.report = dict(reversed(list(investigation.report.items())))

    assert fingerprint(records) == original


def test_fingerprint_preserves_action_order(records):
    attempt, _ = records

    original = fingerprint(records)

    actions = attempt.plan["actions"]

    actions[0], actions[1] = actions[1], actions[0]

    assert fingerprint(records) != original


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("summary", "Modified remediation summary"),
        ("limitations", ["Different limitations"]),
    ],
)
def test_fingerprint_detects_modified_plan(
    records,
    field,
    value,
):
    attempt, _ = records

    original = fingerprint(records)

    attempt.plan[field] = value

    assert fingerprint(records) != original


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("reason", "Modified action reasoning"),
        ("evidence_ids", ["E999"]),
        ("target_service", "production-api"),
        ("action", "inspect_service_logs"),
    ],
)
def test_fingerprint_detects_modified_action(
    records,
    field,
    value,
):
    attempt, _ = records

    original = fingerprint(records)

    attempt.plan["actions"][0][field] = value

    assert fingerprint(records) != original


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("risk_level", "low"),
        ("changes_state", False),
        ("requires_approval", False),
        ("model_name", "openai/gpt-oss-120b"),
    ],
)
def test_fingerprint_detects_modified_metadata(
    records,
    field,
    value,
):
    attempt, _ = records

    original = fingerprint(records)

    setattr(attempt, field, value)

    assert fingerprint(records) != original


def test_fingerprint_is_bound_to_remediation_attempt(records):
    attempt, _ = records

    original = fingerprint(records)

    attempt.id = uuid4()

    assert fingerprint(records) != original


def test_fingerprint_is_bound_to_investigation(records):
    attempt, investigation = records

    original = fingerprint(records)

    investigation.id = uuid4()
    attempt.investigation_id = investigation.id

    assert fingerprint(records) != original


@pytest.mark.parametrize(
    "field",
    [
        "incident_context",
        "report",
        "evidence",
    ],
)
def test_fingerprint_detects_modified_investigation(
    records,
    field,
):
    _, investigation = records

    original = fingerprint(records)

    if field == "incident_context":
        investigation.incident_context["severity"] = "high"

    elif field == "report":
        investigation.report["summary"] = "Modified investigation"

    else:
        investigation.evidence[0]["summary"] = "error_rate_percent=0%"

    assert fingerprint(records) != original


def test_fingerprint_rejects_mismatched_investigation(records):
    attempt, _ = records

    attempt.investigation_id = uuid4()

    with pytest.raises(
        ValueError,
        match="Investigation mismatch",
    ):
        fingerprint(records)


@pytest.mark.parametrize(
    "status",
    ["abstained", "failed"],
)
def test_fingerprint_rejects_nonplanned_attempt(
    records,
    status,
):
    attempt, _ = records

    attempt.status = status
    attempt.plan = None

    with pytest.raises(
        ValueError,
        match="Remediation attempt is not planned",
    ):
        fingerprint(records)


def test_fingerprint_rejects_missing_plan(records):
    attempt, _ = records

    attempt.plan = None

    with pytest.raises(
        ValueError,
        match="Remediation plan is missing",
    ):
        fingerprint(records)
