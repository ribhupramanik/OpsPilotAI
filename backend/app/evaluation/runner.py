from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Literal

from langchain_groq import ChatGroq

from app.agents.graph import (
    InvestigationAgent,
    InvestigationExecutionError,
)
from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
)
from app.agents.tools import ToolResult
from app.evaluation.cases import EvaluationCase
from app.evaluation.scoring import (
    EvaluationScore,
    score_evaluation,
)
from app.remediation.planner import (
    RemediationAbstention,
    RemediationPlanner,
    RemediationPlanningError,
)
from app.remediation.schemas import RemediationPlan

EvaluationErrorStage = Literal[
    "investigation",
    "planning",
]


class ReplayInvestigationTools:
    def __init__(
        self,
        case: EvaluationCase,
    ) -> None:
        self._case = case

    def _validate_context(
        self,
        context: IncidentContext,
    ) -> None:
        if context != self._case.context:
            raise ValueError("Evaluation context mismatch")

    def get_metrics(
        self,
        context: IncidentContext,
    ) -> ToolResult:
        self._validate_context(context)

        return self._case.metrics_result

    def get_logs(
        self,
        context: IncidentContext,
    ) -> ToolResult:
        self._validate_context(context)

        return self._case.logs_result


@dataclass(frozen=True, slots=True)
class EvaluationRunResult:
    case_id: str
    investigation_seconds: float
    report: InvestigationReport | None = None
    evidence: tuple[EvidenceRecord, ...] = ()
    plan: RemediationPlan | RemediationAbstention | None = None
    score: EvaluationScore | None = None
    tool_calls_used: int | None = None
    planning_seconds: float | None = None
    error_stage: EvaluationErrorStage | None = None
    error_code: str | None = None
    error_detail: str | None = None

    @property
    def total_seconds(self) -> float:
        return self.investigation_seconds + (self.planning_seconds or 0.0)

    @property
    def passed(self) -> bool:
        return self.error_code is None and self.score is not None and self.score.passed


def run_evaluation_case(
    *,
    case: EvaluationCase,
    model: ChatGroq,
    clock: Callable[[], float] = monotonic,
) -> EvaluationRunResult:
    started_at = clock()

    try:
        agent = InvestigationAgent(
            model=model,
            tools=ReplayInvestigationTools(case),
        )

        state = agent.investigate(
            case.context,
        )

        report = InvestigationReport.model_validate(
            state["report"],
        )

    except InvestigationExecutionError as exc:
        error_code = exc.code
        error_detail = exc.detail

    except ValueError:
        error_code = "invalid_output"
        error_detail = None

    else:
        investigation_finished_at = clock()

        investigation_seconds = investigation_finished_at - started_at

        evidence = tuple(
            state["evidence"],
        )

        plan = None
        planning_seconds = None
        error_stage = None
        error_code = None
        error_detail = None

        if report.status == "completed" and evidence:
            try:
                planner = RemediationPlanner(
                    model=model,
                )

                plan = planner.propose(
                    context=case.context,
                    report=report,
                    evidence=evidence,
                )

            except RemediationPlanningError as exc:
                error_stage = "planning"
                error_code = exc.code
                error_detail = exc.detail

            planning_seconds = clock() - investigation_finished_at

        score = score_evaluation(
            case=case,
            report=report,
            evidence=evidence,
            plan=plan,
        )

        return EvaluationRunResult(
            case_id=case.case_id,
            report=report,
            evidence=evidence,
            plan=plan,
            score=score,
            tool_calls_used=state["tool_calls_used"],
            investigation_seconds=investigation_seconds,
            planning_seconds=planning_seconds,
            error_stage=error_stage,
            error_code=error_code,
            error_detail=error_detail,
        )

    return EvaluationRunResult(
        case_id=case.case_id,
        investigation_seconds=clock() - started_at,
        error_stage="investigation",
        error_code=error_code,
        error_detail=error_detail,
    )
