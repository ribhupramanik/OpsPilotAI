import hashlib
import json

from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt

FINGERPRINT_VERSION = 1


def compute_review_fingerprint(
    *,
    attempt: RemediationAttempt,
    investigation: Investigation,
) -> str:
    if attempt.investigation_id != investigation.id:
        raise ValueError("Investigation mismatch")

    if attempt.status != "planned":
        raise ValueError("Remediation attempt is not planned")

    if attempt.plan is None:
        raise ValueError("Remediation plan is missing")

    payload = {
        "fingerprint_version": FINGERPRINT_VERSION,
        "remediation_attempt": {
            "id": str(attempt.id),
            "investigation_id": str(attempt.investigation_id),
            "model_name": attempt.model_name,
            "status": attempt.status,
            "plan": attempt.plan,
            "risk_level": attempt.risk_level,
            "changes_state": attempt.changes_state,
            "requires_approval": attempt.requires_approval,
        },
        "investigation": {
            "id": str(investigation.id),
            "incident_id": str(investigation.incident_id),
            "model_name": investigation.model_name,
            "status": investigation.status,
            "incident_context": investigation.incident_context,
            "report": investigation.report,
            "evidence": investigation.evidence,
            "tool_calls_used": investigation.tool_calls_used,
        },
    }

    canonical_payload = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )

    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
