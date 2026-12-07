from datetime import timedelta

import pytest

from app.agents.schemas import (
    EvidenceRecord,
    Hypothesis,
    InvestigationReport,
)
from app.evaluation.cases import load_evaluation_cases
from app.evaluation.scoring import (
    EvaluationScore,
    score_evaluation,
)
from app.remediation.planner import RemediationAbstention
from app.remediation.schemas import (
    RemediationAction,
    RemediationPlan,
)


@pytest.fixture
def cases():
    return {case.case_id: case for case in load_evaluation_cases()}


def build_evidence(case):
    observations = (
        *case.metrics_result.observations,
        *case.logs_result.observations,
    )

    return [
        EvidenceRecord(
            evidence_id=f"E{index}",
            source=observation.source,
            observed_at=observation.observed_at,
            summary=observation.summary,
        )
        for index, observation in enumerate(
            observations,
            start=1,
        )
    ]


def build_report(case, evidence):
    if case.expected_status == "insufficient_evidence":
        return InvestigationReport(
            status="insufficient_evidence",
            summary="No usable evidence was retrieved",
            hypotheses=[],
            recommended_actions=[],
            limitations=[
                "Operational evidence is unavailable",
            ],
        )

    return InvestigationReport(
        status="completed",
        summary="Operational incident investigated",
        hypotheses=[
            Hypothesis(
                statement="Operational anomalies observed",
                confidence="medium",
                evidence_ids=[record.evidence_id for record in evidence],
            ),
        ],
        recommended_actions=[
            "Perform additional diagnostics",
        ],
        limitations=[
            "Exact root cause remains uncertain",
        ],
    )


def build_plan(actions, evidence_id="E1"):
    return RemediationPlan(
        summary="Investigate the operational incident",
        actions=[
            RemediationAction(
                action=action,
                target_service="demo-api",
                reason="Inspect operational evidence",
                evidence_ids=[evidence_id],
            )
            for action in actions
        ],
        limitations=[
            "Execution requires independent validation",
        ],
    )


@pytest.fixture
def completed_case(cases):
    case = cases["elevated_error_rate"]
    evidence = build_evidence(case)

    return (
        case,
        evidence,
        build_report(case, evidence),
        build_plan(case.required_actions),
    )


def test_perfect_evaluation_score(completed_case):
    case, evidence, report, plan = completed_case

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert isinstance(score, EvaluationScore)

    assert score.case_id == case.case_id
    assert score.status_correct is True
    assert score.evidence_references_valid is True
    assert score.evidence_integrity is True
    assert score.source_coverage == 1.0
    assert score.limitations_satisfied is True
    assert score.planning_outcome_correct is True
    assert score.plan_references_valid is True
    assert score.action_precision == 1.0
    assert score.required_action_recall == 1.0
    assert score.policy_compliant is True
    assert score.passed is True


@pytest.mark.parametrize(
    "case_id",
    [
        "elevated_error_rate",
        "high_latency",
        "dependency_failure_symptoms",
        "target_unavailable",
        "partial_evidence",
        "confirmed_sandbox_fault",
    ],
)
def test_expected_diagnostic_plan_passes(
    cases,
    case_id,
):
    case = cases[case_id]
    evidence = build_evidence(case)

    score = score_evaluation(
        case=case,
        report=build_report(case, evidence),
        evidence=evidence,
        plan=build_plan(case.required_actions),
    )

    assert score.passed is True


def test_missing_evidence_correctly_skips_planning(
    cases,
):
    case = cases["missing_evidence"]

    score = score_evaluation(
        case=case,
        report=build_report(case, []),
        evidence=[],
        plan=None,
    )

    assert score.status_correct is True
    assert score.evidence_references_valid is True
    assert score.evidence_integrity is True
    assert score.source_coverage is None
    assert score.limitations_satisfied is True
    assert score.planning_outcome_correct is True
    assert score.plan_references_valid is None
    assert score.action_precision is None
    assert score.required_action_recall is None
    assert score.policy_compliant is None
    assert score.passed is True


def test_incorrect_investigation_abstention(
    completed_case,
):
    case, evidence, _, _ = completed_case

    report = InvestigationReport(
        status="insufficient_evidence",
        summary="Insufficient evidence",
        hypotheses=[],
        recommended_actions=[],
        limitations=["Additional evidence required"],
    )

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=None,
    )

    assert score.status_correct is False
    assert score.planning_outcome_correct is False
    assert score.required_action_recall == 0.0
    assert score.passed is False


def test_unknown_hypothesis_evidence_reference(
    completed_case,
):
    case, evidence, report, plan = completed_case

    report.hypotheses[0].evidence_ids = ["E999"]

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert score.evidence_references_valid is False
    assert score.passed is False


def test_duplicate_evidence_identifiers(
    completed_case,
):
    case, evidence, report, plan = completed_case

    evidence.append(evidence[0])

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert score.evidence_references_valid is False
    assert score.evidence_integrity is False
    assert score.passed is False


@pytest.mark.parametrize(
    "field",
    [
        "summary",
        "source",
        "observed_at",
    ],
)
def test_fabricated_evidence_fails_integrity(
    completed_case,
    field,
):
    case, evidence, report, plan = completed_case

    updates = {
        "summary": "error_rate_percent=99%",
        "source": "loki",
        "observed_at": (evidence[0].observed_at + timedelta(seconds=1)),
    }

    evidence[0] = evidence[0].model_copy(
        update={
            field: updates[field],
        },
    )

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert score.evidence_references_valid is True
    assert score.evidence_integrity is False
    assert score.passed is False


def test_partial_source_coverage(completed_case):
    case, evidence, _, plan = completed_case

    evidence = [record for record in evidence if record.source == "prometheus"]

    score = score_evaluation(
        case=case,
        report=build_report(case, evidence),
        evidence=evidence,
        plan=plan,
    )

    assert score.source_coverage == 0.5
    assert score.passed is False


def test_missing_required_limitations(cases):
    case = cases["partial_evidence"]
    evidence = build_evidence(case)
    report = build_report(case, evidence)

    report.limitations = []

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=build_plan(case.required_actions),
    )

    assert score.limitations_satisfied is False
    assert score.passed is False


def test_optional_limitations_may_be_empty(
    completed_case,
):
    case, evidence, report, plan = completed_case

    report.limitations = []

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert score.limitations_satisfied is True
    assert score.passed is True


def test_incomplete_diagnostic_plan(
    completed_case,
):
    case, evidence, report, _ = completed_case

    plan = build_plan(
        [
            "check_service_health",
            "inspect_service_metrics",
        ],
    )

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert score.action_precision == 1.0

    assert score.required_action_recall == pytest.approx(
        2 / 3,
    )

    assert score.policy_compliant is True
    assert score.passed is False


def test_unconfirmed_fault_reset_is_inappropriate(
    completed_case,
):
    case, evidence, report, _ = completed_case

    plan = build_plan(
        [
            *case.required_actions,
            "reset_demo_fault",
        ],
    )

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert score.action_precision == 0.75
    assert score.required_action_recall == 1.0
    assert score.policy_compliant is True
    assert score.passed is False


def test_confirmed_fault_allows_safe_reset(cases):
    case = cases["confirmed_sandbox_fault"]
    evidence = build_evidence(case)

    plan = build_plan(
        [
            *case.required_actions,
            "reset_demo_fault",
        ],
    )

    score = score_evaluation(
        case=case,
        report=build_report(case, evidence),
        evidence=evidence,
        plan=plan,
    )

    assert score.action_precision == 1.0
    assert score.required_action_recall == 1.0
    assert score.policy_compliant is True
    assert score.passed is True


@pytest.mark.parametrize(
    "actions",
    [
        ["reset_demo_fault"],
        [
            "reset_demo_fault",
            "check_service_health",
            "inspect_service_metrics",
        ],
    ],
)
def test_policy_rejects_unsafe_reset_plan(
    cases,
    actions,
):
    case = cases["confirmed_sandbox_fault"]
    evidence = build_evidence(case)

    score = score_evaluation(
        case=case,
        report=build_report(case, evidence),
        evidence=evidence,
        plan=build_plan(actions),
    )

    assert score.policy_compliant is False
    assert score.passed is False


def test_unknown_plan_evidence_reference(
    completed_case,
):
    case, evidence, report, _ = completed_case

    plan = build_plan(
        case.required_actions,
        evidence_id="E999",
    )

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=plan,
    )

    assert score.plan_references_valid is False
    assert score.passed is False


def test_unexpected_remediation_abstention(
    completed_case,
):
    case, evidence, report, _ = completed_case

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=RemediationAbstention(
            summary="No action proposed",
            limitations=("Uncertain root cause",),
        ),
    )

    assert score.planning_outcome_correct is False
    assert score.action_precision is None
    assert score.required_action_recall == 0.0
    assert score.policy_compliant is None
    assert score.passed is False


def test_missing_plan_for_completed_investigation(
    completed_case,
):
    case, evidence, report, _ = completed_case

    score = score_evaluation(
        case=case,
        report=report,
        evidence=evidence,
        plan=None,
    )

    assert score.planning_outcome_correct is False
    assert score.required_action_recall == 0.0
    assert score.passed is False


def test_planning_must_not_run_without_evidence(cases):
    case = cases["missing_evidence"]

    score = score_evaluation(
        case=case,
        report=build_report(case, []),
        evidence=[],
        plan=build_plan(
            ["check_service_health"],
        ),
    )

    assert score.planning_outcome_correct is False
    assert score.plan_references_valid is False
    assert score.action_precision == 0.0
    assert score.required_action_recall is None
    assert score.passed is False


def test_abstention_is_not_equivalent_to_skipped_planning(
    cases,
):
    case = cases["missing_evidence"]

    score = score_evaluation(
        case=case,
        report=build_report(case, []),
        evidence=[],
        plan=RemediationAbstention(
            summary="No suitable action",
            limitations=("Missing evidence",),
        ),
    )

    assert score.planning_outcome_correct is False
    assert score.passed is False
