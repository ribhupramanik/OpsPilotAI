from datetime import datetime
from sys import float_info
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.execution_repository import ExecutionConflictError
from app.remediation.execution_safety import (
    ExecutionSafetyError,
    validate_reset_readiness,
)
from app.remediation.fault_client import FaultState
from app.remediation.reset_evidence import (
    MIN_ERROR_RATE_PERCENT,
    MIN_FAULT_AGE,
    MIN_P95_LATENCY_SECONDS,
    MIN_REQUEST_RATE,
    MIN_SERIES_SAMPLES,
    ResetEvidence,
    validate_reset_evidence_freshness,
)


def _is_aware_datetime(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _is_valid_measurement(value: object) -> bool:
    return type(value) in (int, float) and 0 <= value <= float_info.max


class ResetIntentRepository:
    def __init__(
        self,
        session: Session,
    ) -> None:
        self._session = session

    def record_intent(
        self,
        execution_id: UUID,
        *,
        evidence: ResetEvidence,
        intended_at: datetime,
    ) -> UUID:
        execution = self._session.get(
            RemediationExecution,
            execution_id,
            with_for_update=True,
            populate_existing=True,
        )

        if execution is None:
            raise LookupError("Execution not found")

        action_index = validate_reset_readiness(
            execution,
        )

        fault = self._validate_evidence(
            execution=execution,
            evidence=evidence,
            intended_at=intended_at,
        )

        statement = (
            insert(RemediationResetIntent)
            .values(
                execution_id=execution.id,
                action_index=action_index,
                fault_instance_id=fault.instance_id,
                fault_generation=fault.generation,
                fault_mode=fault.mode,
                fault_changed_at=fault.changed_at,
                evidence_evaluated_at=evidence.evaluation_time,
                scraped_at=evidence.scraped_at,
                intended_at=intended_at,
                evidence_snapshot={
                    "target_instance": evidence.target_instance,
                    "minimum_sample_count": (evidence.minimum_sample_count),
                    "availability": evidence.availability,
                    "request_rate": evidence.request_rate,
                    "error_rate_percent": (evidence.error_rate_percent),
                    "p95_latency_seconds": (evidence.p95_latency_seconds),
                },
            )
            .on_conflict_do_nothing()
            .returning(RemediationResetIntent.execution_id)
        )

        reserved_execution_id = self._session.execute(statement).scalar_one_or_none()

        if reserved_execution_id is None:
            raise ExecutionConflictError("Reset intention already reserved")

        return reserved_execution_id

    @staticmethod
    def _validate_evidence(
        *,
        execution: RemediationExecution,
        evidence: ResetEvidence,
        intended_at: datetime,
    ) -> FaultState:
        try:
            fault = FaultState.model_validate(
                evidence.fault,
            )

        except ValueError:
            raise ExecutionSafetyError("invalid_reset_intent_evidence") from None

        timestamps = (
            execution.started_at,
            evidence.evaluation_time,
            evidence.scraped_at,
            intended_at,
        )

        measurements = (
            evidence.availability,
            evidence.request_rate,
            evidence.error_rate_percent,
            evidence.p95_latency_seconds,
        )

        if (
            fault.mode == "normal"
            or not 0 < fault.generation <= 2**63 - 1
            or not all(_is_aware_datetime(timestamp) for timestamp in timestamps)
            or not (execution.started_at <= evidence.evaluation_time <= intended_at)
            or not (fault.changed_at <= evidence.scraped_at <= evidence.evaluation_time)
            or evidence.evaluation_time - fault.changed_at < MIN_FAULT_AGE
            or not isinstance(evidence.target_instance, str)
            or not evidence.target_instance.strip()
            or evidence.target_instance != evidence.target_instance.strip()
            or not evidence.target_instance.isprintable()
            or type(evidence.minimum_sample_count) is not int
            or evidence.minimum_sample_count < MIN_SERIES_SAMPLES
            or not all(_is_valid_measurement(value) for value in measurements)
            or evidence.availability != 1.0
            or evidence.request_rate < MIN_REQUEST_RATE
            or evidence.error_rate_percent > 100
        ):
            raise ExecutionSafetyError("invalid_reset_intent_evidence")

        if fault.mode == "high_latency":
            confirmed = evidence.p95_latency_seconds >= MIN_P95_LATENCY_SECONDS

        else:
            confirmed = evidence.error_rate_percent >= MIN_ERROR_RATE_PERCENT

        if not confirmed:
            raise ExecutionSafetyError("invalid_reset_intent_evidence")

        validate_reset_evidence_freshness(
            evidence,
            evaluation_time=intended_at,
        )

        return fault
