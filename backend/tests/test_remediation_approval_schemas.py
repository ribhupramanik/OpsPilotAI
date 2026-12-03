import pytest
from pydantic import ValidationError

from app.remediation.approval_schemas import ApprovalRequest


def make_request(**overrides):
    values = {
        "decision": "approved",
        "reason": "Reviewed the proposed sandbox recovery actions",
        "review_fingerprint": "a" * 64,
    }

    values.update(overrides)

    return ApprovalRequest(**values)


@pytest.mark.parametrize(
    "decision",
    ["approved", "rejected"],
)
def test_approval_request_accepts_supported_decisions(decision):
    request = make_request(decision=decision)

    assert request.decision == decision


@pytest.mark.parametrize(
    "decision",
    [
        "pending",
        "executed",
        "approve",
        "reject",
        "APPROVED",
        "",
    ],
)
def test_approval_request_rejects_unsupported_decisions(decision):
    with pytest.raises(ValidationError):
        make_request(decision=decision)


def test_approval_request_strips_reason_whitespace():
    request = make_request(reason="  Reviewed the remediation proposal  ")

    assert request.reason == "Reviewed the remediation proposal"


@pytest.mark.parametrize(
    "reason",
    [
        "",
        "   ",
        "a" * 501,
        None,
    ],
)
def test_approval_request_rejects_invalid_reason(reason):
    with pytest.raises(ValidationError):
        make_request(reason=reason)


def test_approval_request_accepts_maximum_reason_length():
    request = make_request(reason="a" * 500)

    assert len(request.reason) == 500


@pytest.mark.parametrize(
    "fingerprint",
    [
        "a" * 64,
        "0123456789abcdef" * 4,
        "0" * 64,
    ],
)
def test_approval_request_accepts_valid_fingerprint(fingerprint):
    request = make_request(review_fingerprint=fingerprint)

    assert request.review_fingerprint == fingerprint


@pytest.mark.parametrize(
    "fingerprint",
    [
        "",
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "A" * 64,
        " " + "a" * 64,
        "a" * 64 + " ",
        None,
    ],
)
def test_approval_request_rejects_invalid_fingerprint(fingerprint):
    with pytest.raises(ValidationError):
        make_request(review_fingerprint=fingerprint)


@pytest.mark.parametrize(
    "field",
    [
        "decision",
        "reason",
        "review_fingerprint",
    ],
)
def test_approval_request_requires_all_fields(field):
    values = make_request().model_dump()

    del values[field]

    with pytest.raises(ValidationError):
        ApprovalRequest.model_validate(values)


@pytest.mark.parametrize(
    "field",
    [
        "reviewer_id",
        "reviewer_name",
        "approved_by",
        "decided_at",
        "attempt_id",
        "risk_level",
        "requires_approval",
        "changes_state",
        "executed",
        "status",
    ],
)
def test_approval_request_rejects_unexpected_fields(field):
    with pytest.raises(ValidationError):
        make_request(**{field: "untrusted_value"})


def test_approval_request_serializes_expected_fields():
    request = make_request()

    assert request.model_dump(mode="json") == {
        "decision": "approved",
        "reason": "Reviewed the proposed sandbox recovery actions",
        "review_fingerprint": "a" * 64,
    }
