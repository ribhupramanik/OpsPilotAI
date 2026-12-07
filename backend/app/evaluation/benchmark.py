import argparse
import json
import math
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, fields
from pathlib import Path
from statistics import mean, median
from time import sleep

from langchain_groq import ChatGroq
from pydantic import ValidationError

from app.agents.config import LLMSettings
from app.agents.llm import create_llm
from app.evaluation.cases import load_evaluation_cases
from app.evaluation.runner import (
    EvaluationRunResult,
    run_evaluation_case,
)
from app.evaluation.scoring import EvaluationScore
from app.remediation.planner import RemediationAbstention
from app.remediation.schemas import RemediationPlan

MAX_REPETITIONS = 10
MAX_CASE_DELAY_SECONDS = 300
SCHEMA_VERSION = 1

METRIC_NAMES = tuple(
    field.name for field in fields(EvaluationScore) if field.name != "case_id"
)


def _summarize_metric(
    values: Sequence[float | bool],
) -> dict:
    return {
        "mean": float(mean(values)) if values else None,
        "sample_count": len(values),
    }


def _summarize_latency(
    values: Sequence[float],
) -> dict:
    if not values:
        return {
            "sample_count": 0,
            "mean": None,
            "median": None,
            "p95": None,
        }

    ordered = sorted(values)

    p95_index = (
        math.ceil(
            0.95 * len(ordered),
        )
        - 1
    )

    return {
        "sample_count": len(ordered),
        "mean": float(mean(ordered)),
        "median": float(median(ordered)),
        "p95": ordered[p95_index],
    }


def summarize_results(
    results: Sequence[EvaluationRunResult],
) -> dict:
    if not results:
        raise ValueError("Benchmark results cannot be empty")

    passed_runs = sum(result.passed for result in results)

    processing_failures = sum(result.error_code is not None for result in results)

    quality_failures = len(results) - passed_runs - processing_failures

    error_counts = Counter(
        f"{result.error_stage}:{result.error_code}"
        for result in results
        if result.error_code is not None
    )

    error_detail_counts = Counter(
        f"{result.error_stage}:{result.error_detail}"
        for result in results
        if result.error_detail is not None
    )

    metrics = {}

    for name in METRIC_NAMES:
        values = [
            getattr(result.score, name)
            for result in results
            if result.score is not None and getattr(result.score, name) is not None
        ]

        metrics[name] = _summarize_metric(
            values,
        )

    return {
        "total_runs": len(results),
        "passed_runs": passed_runs,
        "quality_failures": quality_failures,
        "processing_failures": processing_failures,
        "pass_rate": passed_runs / len(results),
        "error_counts": dict(
            sorted(error_counts.items()),
        ),
        "error_detail_counts": dict(
            sorted(error_detail_counts.items()),
        ),
        "metrics": metrics,
        "latency_seconds": {
            "investigation": _summarize_latency(
                [result.investigation_seconds for result in results],
            ),
            "planning": _summarize_latency(
                [
                    result.planning_seconds
                    for result in results
                    if result.planning_seconds is not None
                ],
            ),
            "total": _summarize_latency(
                [result.total_seconds for result in results],
            ),
        },
    }


def _serialize_result(
    result: EvaluationRunResult,
    *,
    repetition: int,
) -> dict:
    plan = None

    if isinstance(result.plan, RemediationPlan):
        plan = {
            "outcome": "plan",
            "value": result.plan.model_dump(
                mode="json",
            ),
        }

    elif isinstance(result.plan, RemediationAbstention):
        plan = {
            "outcome": "abstained",
            "value": {
                "summary": result.plan.summary,
                "limitations": list(
                    result.plan.limitations,
                ),
            },
        }

    score = None

    if result.score is not None:
        score = {
            **asdict(result.score),
            "passed": result.score.passed,
        }

    return {
        "repetition": repetition,
        "case_id": result.case_id,
        "passed": result.passed,
        "investigation_seconds": result.investigation_seconds,
        "planning_seconds": result.planning_seconds,
        "total_seconds": result.total_seconds,
        "tool_calls_used": result.tool_calls_used,
        "report": (
            result.report.model_dump(mode="json") if result.report is not None else None
        ),
        "evidence": [record.model_dump(mode="json") for record in result.evidence],
        "plan": plan,
        "score": score,
        "error_stage": result.error_stage,
        "error_code": result.error_code,
        "error_detail": result.error_detail,
    }


def run_benchmark(
    *,
    model: ChatGroq,
    model_name: str,
    repetitions: int = 1,
    case_delay_seconds: int = 0,
    show_progress: bool = False,
) -> dict:
    if type(repetitions) is not int or not 1 <= repetitions <= MAX_REPETITIONS:
        raise ValueError("Invalid benchmark repetitions")

    if (
        type(case_delay_seconds) is not int
        or not 0 <= case_delay_seconds <= MAX_CASE_DELAY_SECONDS
    ):
        raise ValueError("Invalid benchmark case delay")

    results = []
    serialized_runs = []

    case_count = len(load_evaluation_cases())
    total_runs = case_count * repetitions

    for repetition in range(
        1,
        repetitions + 1,
    ):
        for case in load_evaluation_cases():
            if results and case_delay_seconds:
                if show_progress:
                    print(
                        f"Pacing: {case_delay_seconds} seconds",
                        file=sys.stderr,
                        flush=True,
                    )

                sleep(case_delay_seconds)

            current_run = len(results) + 1

            if show_progress:
                print(
                    f"[{current_run}/{total_runs}] "
                    f"Running: {case.case_id} "
                    f"(repetition {repetition}/{repetitions})",
                    file=sys.stderr,
                    flush=True,
                )

            result = run_evaluation_case(
                case=case,
                model=model,
            )

            results.append(result)

            serialized_runs.append(
                _serialize_result(
                    result,
                    repetition=repetition,
                ),
            )

            if show_progress:
                outcome = "PASS" if result.passed else "FAIL"

                detail = result.error_detail or result.error_code or "quality_failure"

                suffix = "" if result.passed else f" | {detail}"

                print(
                    f"[{current_run}/{total_runs}] "
                    f"{outcome}: {case.case_id} "
                    f"({result.total_seconds:.2f}s)"
                    f"{suffix}",
                    file=sys.stderr,
                    flush=True,
                )

    case_ids = dict.fromkeys(result.case_id for result in results)

    return {
        "schema_version": SCHEMA_VERSION,
        "model": model_name,
        "repetitions": repetitions,
        "case_count": case_count,
        "case_delay_seconds": case_delay_seconds,
        "summary": summarize_results(results),
        "case_summaries": {
            case_id: summarize_results(
                [result for result in results if result.case_id == case_id],
            )
            for case_id in case_ids
        },
        "runs": serialized_runs,
    }


def main(
    argv: Sequence[str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        description=("Evaluate OpsPilotAI using replayed operational evidence."),
    )

    parser.add_argument(
        "--repetitions",
        type=int,
        choices=range(
            1,
            MAX_REPETITIONS + 1,
        ),
        default=1,
    )

    parser.add_argument(
        "--output",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--case-delay-seconds",
        type=int,
        default=0,
        metavar="SECONDS",
        help="Delay between cases, from 0 to 300 seconds",
    )

    arguments = parser.parse_args(argv)

    if not (0 <= arguments.case_delay_seconds <= MAX_CASE_DELAY_SECONDS):
        parser.error(
            "Invalid benchmark case delay",
        )

    try:
        settings = LLMSettings()

    except ValidationError:
        print(
            "Benchmark configuration unavailable",
            file=sys.stderr,
        )

        return 2

    model = create_llm(settings)

    report = run_benchmark(
        model=model,
        model_name=settings.model,
        repetitions=arguments.repetitions,
        case_delay_seconds=arguments.case_delay_seconds,
        show_progress=True,
    )

    try:
        arguments.output.write_text(
            json.dumps(
                report,
                indent=2,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
        )

    except OSError:
        print(
            "Unable to write benchmark report",
            file=sys.stderr,
        )

        return 2

    summary = report["summary"]

    print(
        f"Model: {report['model']}\n"
        f"Total evaluations: {summary['total_runs']}\n"
        f"Passed evaluations: {summary['passed_runs']}\n"
        f"Pass rate: {summary['pass_rate']:.2%}\n"
        f"Report: {arguments.output}",
    )

    return 0 if summary["pass_rate"] == 1.0 else 1
