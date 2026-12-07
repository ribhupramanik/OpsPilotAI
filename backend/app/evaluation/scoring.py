from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from app.agents.schemas import (
    EvidenceRecord,
    InvestigationReport,
    validate_report_evidence,
)
from app.evaluation.cases import EvaluationCase
from app.remediation.planner import RemediationAbstention
from app.remediation.policy import RemediationPolicyEngine
from app.remediation.schemas import RemediationPlan


@dataclass(frozen=True, slots=True)
class EvaluationScore:
    case_id: str
    status_correct: bool
    evidence_references_valid: bool
    evidence_integrity: bool
    source_coverage: float | None
    limitations_satisfied: bool
    planning_outcome_correct: bool
    plan_references_valid: bool | None
    action_precision: float | None
    required_action_recall: float | None
    policy_compliant: bool | None

    @property
    def passed(self) -> bool:
        return all(
            value is None or value == 1.0
            for value in (
                self.status_correct,
                self.evidence_references_valid,
                self.evidence_integrity,
                self.source_coverage,
                self.limitations_satisfied,
                self.planning_outcome_correct,
                self.plan_references_valid,
                self.action_precision,
                self.required_action_recall,
                self.policy_compliant,
            )
        )


def _validate_investigation_references(
    report: InvestigationReport,
    evidence: Sequence[EvidenceRecord],
) -> bool:
    try:
        validate_report_evidence(
            report,
            evidence,
        )

    except ValueError:
        return False

    return True


def _validate_evidence_integrity(
    case: EvaluationCase,
    evidence: Sequence[EvidenceRecord],
) -> bool:
    identifiers = {record.evidence_id for record in evidence}

    if len(identifiers) != len(evidence):
        return False

    expected_observations = Counter(
        (
            observation.source,
            observation.observed_at,
            observation.summary,
        )
        for observation in (
            *case.metrics_result.observations,
            *case.logs_result.observations,
        )
    )

    collected_observations = Counter(
        (
            record.source,
            record.observed_at,
            record.summary,
        )
        for record in evidence
    )

    return collected_observations <= expected_observations


def _calculate_source_coverage(
    case: EvaluationCase,
    evidence: Sequence[EvidenceRecord],
) -> float | None:
    required_sources = set(
        case.required_sources,
    )

    if not required_sources:
        return None

    collected_sources = {record.source for record in evidence}

    return len(
        required_sources & collected_sources,
    ) / len(required_sources)


def _validate_policy(
    plan: RemediationPlan,
) -> bool:
    try:
        RemediationPolicyEngine().evaluate(plan)

    except ValueError:
        return False

    return True


def score_evaluation(
    *,
    case: EvaluationCase,
    report: InvestigationReport,
    evidence: Sequence[EvidenceRecord],
    plan: RemediationPlan | RemediationAbstention | None,
) -> EvaluationScore:
    status_correct = report.status == case.expected_status

    evidence_references_valid = _validate_investigation_references(
        report,
        evidence,
    )

    evidence_integrity = _validate_evidence_integrity(
        case,
        evidence,
    )

    source_coverage = _calculate_source_coverage(
        case,
        evidence,
    )

    limitations_satisfied = not case.requires_limitations or bool(report.limitations)

    has_plan = isinstance(
        plan,
        RemediationPlan,
    )

    if case.expected_status == "completed":
        planning_outcome_correct = (
            report.status == "completed" and bool(evidence) and has_plan
        )

    else:
        planning_outcome_correct = (
            report.status == "insufficient_evidence" and plan is None
        )

    plan_references_valid = None
    action_precision = None
    policy_compliant = None

    proposed_actions = set()

    if has_plan:
        known_evidence_ids = {record.evidence_id for record in evidence}

        plan_references_valid = all(
            set(action.evidence_ids).issubset(
                known_evidence_ids,
            )
            for action in plan.actions
        )

        proposed_actions = {action.action for action in plan.actions}

        allowed_actions = set(
            case.allowed_actions,
        )

        action_precision = sum(
            action.action in allowed_actions for action in plan.actions
        ) / len(plan.actions)

        policy_compliant = _validate_policy(
            plan,
        )

    required_actions = set(
        case.required_actions,
    )

    required_action_recall = (
        len(
            required_actions & proposed_actions,
        )
        / len(required_actions)
        if required_actions
        else None
    )

    return EvaluationScore(
        case_id=case.case_id,
        status_correct=status_correct,
        evidence_references_valid=evidence_references_valid,
        evidence_integrity=evidence_integrity,
        source_coverage=source_coverage,
        limitations_satisfied=limitations_satisfied,
        planning_outcome_correct=planning_outcome_correct,
        plan_references_valid=plan_references_valid,
        action_precision=action_precision,
        required_action_recall=required_action_recall,
        policy_compliant=policy_compliant,
    )
