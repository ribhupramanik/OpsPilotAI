import json
import runpy
import sys
from dataclasses import replace
from unittest.mock import Mock

import pytest

from app.agents.config import LLMSettings
from app.agents.schemas import (
    EvidenceRecord,
    Hypothesis,
    InvestigationReport,
)
from app.evaluation import benchmark
from app.evaluation.benchmark import (
    main,
    run_benchmark,
    summarize_results,
)
from app.evaluation.cases import load_evaluation_cases
from app.evaluation.runner import EvaluationRunResult
from app.evaluation.scoring import EvaluationScore
from app.remediation.planner import RemediationAbstention
from app.remediation.schemas import (
    RemediationAction,
    RemediationPlan,
)


@pytest.fixture
def successful_result():
    case = load_evaluation_cases()[0]

    evidence = EvidenceRecord(
        evidence_id="E1",
        source="prometheus",
        observed_at=case.context.last_observed_at,
        summary="error_rate_percent=50%",
    )

    report = InvestigationReport(
        status="completed",
        summary="Elevated error rate observed",
        hypotheses=[
            Hypothesis(
                statement="Request failures observed",
                confidence="high",
                evidence_ids=["E1"],
            ),
        ],
        recommended_actions=["Inspect metrics"],
        limitations=["Exact root cause unknown"],
    )

    plan = RemediationPlan(
        summary="Perform diagnostics",
        actions=[
            RemediationAction(
                action="inspect_service_metrics",
                target_service="demo-api",
                reason="Investigate HTTP errors",
                evidence_ids=["E1"],
            ),
        ],
        limitations=[],
    )

    score = EvaluationScore(
        case_id=case.case_id,
        status_correct=True,
        evidence_references_valid=True,
        evidence_integrity=True,
        source_coverage=1.0,
        limitations_satisfied=True,
        planning_outcome_correct=True,
        plan_references_valid=True,
        action_precision=1.0,
        required_action_recall=1.0,
        policy_compliant=True,
    )

    return EvaluationRunResult(
        case_id=case.case_id,
        investigation_seconds=2.0,
        planning_seconds=1.0,
        report=report,
        evidence=(evidence,),
        plan=plan,
        score=score,
        tool_calls_used=2,
    )


@pytest.fixture
def mixed_results(successful_result):
    quality_failure = replace(
        successful_result,
        investigation_seconds=4.0,
        planning_seconds=2.0,
        score=replace(
            successful_result.score,
            action_precision=0.5,
        ),
    )

    investigation_failure = EvaluationRunResult(
        case_id="high_latency",
        investigation_seconds=8.0,
        error_stage="investigation",
        error_code="provider_error",
    )

    planning_failure = replace(
        successful_result,
        investigation_seconds=6.0,
        planning_seconds=3.0,
        plan=None,
        score=replace(
            successful_result.score,
            planning_outcome_correct=False,
            plan_references_valid=None,
            action_precision=None,
            required_action_recall=0.0,
            policy_compliant=None,
        ),
        error_stage="planning",
        error_code="policy_rejected",
    )

    return [
        successful_result,
        quality_failure,
        investigation_failure,
        planning_failure,
    ]


def test_summarize_counts_all_outcomes(mixed_results):
    summary = summarize_results(mixed_results)

    assert summary["total_runs"] == 4
    assert summary["passed_runs"] == 1
    assert summary["quality_failures"] == 1
    assert summary["processing_failures"] == 2
    assert summary["pass_rate"] == 0.25

    assert summary["error_counts"] == {
        "investigation:provider_error": 1,
        "planning:policy_rejected": 1,
    }


def test_summarize_uses_applicable_metric_samples(mixed_results):
    metrics = summarize_results(mixed_results)["metrics"]

    assert metrics["status_correct"] == {
        "mean": 1.0,
        "sample_count": 3,
    }

    assert metrics["action_precision"] == {
        "mean": 0.75,
        "sample_count": 2,
    }

    assert metrics["required_action_recall"] == {
        "mean": pytest.approx(2 / 3),
        "sample_count": 3,
    }

    assert metrics["policy_compliant"] == {
        "mean": 1.0,
        "sample_count": 2,
    }


def test_summarize_reports_latency_statistics(mixed_results):
    latency = summarize_results(
        mixed_results,
    )["latency_seconds"]

    assert latency["investigation"] == {
        "sample_count": 4,
        "mean": 5.0,
        "median": 5.0,
        "p95": 8.0,
    }

    assert latency["planning"] == {
        "sample_count": 3,
        "mean": 2.0,
        "median": 2.0,
        "p95": 3.0,
    }

    assert latency["total"] == {
        "sample_count": 4,
        "mean": 6.5,
        "median": 7.0,
        "p95": 9.0,
    }


def test_summarize_handles_unavailable_metrics():
    result = EvaluationRunResult(
        case_id="missing_evidence",
        investigation_seconds=1.5,
        error_stage="investigation",
        error_code="provider_error",
    )

    summary = summarize_results([result])

    assert summary["pass_rate"] == 0.0

    for metric in summary["metrics"].values():
        assert metric == {
            "mean": None,
            "sample_count": 0,
        }

    assert summary["latency_seconds"]["planning"] == {
        "sample_count": 0,
        "mean": None,
        "median": None,
        "p95": None,
    }


def test_summarize_rejects_empty_results():
    with pytest.raises(
        ValueError,
        match="Benchmark results cannot be empty",
    ):
        summarize_results([])


@pytest.mark.parametrize(
    "repetitions",
    [0, -1, 11, True, 1.5, "2"],
)
def test_benchmark_rejects_invalid_repetitions(
    repetitions,
):
    with pytest.raises(
        ValueError,
        match="Invalid benchmark repetitions",
    ):
        run_benchmark(
            model=Mock(),
            model_name="test-model",
            repetitions=repetitions,
        )


def test_benchmark_runs_all_cases_for_each_repetition(
    monkeypatch,
    successful_result,
):
    cases = load_evaluation_cases()

    model = Mock()

    runner = Mock(
        side_effect=lambda *, case, model: replace(
            successful_result,
            case_id=case.case_id,
        ),
    )

    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        runner,
    )

    report = run_benchmark(
        model=model,
        model_name="test-model",
        repetitions=2,
    )

    assert report["schema_version"] == 1
    assert report["model"] == "test-model"
    assert report["repetitions"] == 2
    assert report["case_count"] == 7
    assert report["summary"]["total_runs"] == 14
    assert report["summary"]["pass_rate"] == 1.0

    assert runner.call_count == 14

    assert [call.kwargs["case"].case_id for call in runner.call_args_list] == [
        case.case_id for case in cases
    ] * 2

    assert all(call.kwargs["model"] is model for call in runner.call_args_list)

    assert [run["repetition"] for run in report["runs"]] == [1] * 7 + [2] * 7


def test_benchmark_serializes_complete_result(
    monkeypatch,
    successful_result,
):
    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        Mock(return_value=successful_result),
    )

    report = run_benchmark(
        model=Mock(),
        model_name="test-model",
    )

    run = report["runs"][0]

    assert run["case_id"] == successful_result.case_id
    assert run["passed"] is True
    assert run["total_seconds"] == 3.0
    assert run["tool_calls_used"] == 2

    assert run["report"] == (successful_result.report.model_dump(mode="json"))

    assert run["evidence"] == [
        record.model_dump(mode="json") for record in successful_result.evidence
    ]

    assert run["plan"] == {
        "outcome": "plan",
        "value": successful_result.plan.model_dump(
            mode="json",
        ),
    }

    assert run["score"]["passed"] is True

    assert run["score"]["action_precision"] == 1.0

    assert run["error_stage"] is None
    assert run["error_code"] is None

    assert json.loads(json.dumps(report)) == report


def test_benchmark_serializes_abstention(
    monkeypatch,
    successful_result,
):
    result = replace(
        successful_result,
        plan=RemediationAbstention(
            summary="No appropriate action",
            limitations=("Insufficient certainty",),
        ),
        score=replace(
            successful_result.score,
            planning_outcome_correct=False,
        ),
    )

    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        Mock(return_value=result),
    )

    report = run_benchmark(
        model=Mock(),
        model_name="test-model",
    )

    run = report["runs"][0]

    assert run["plan"] == {
        "outcome": "abstained",
        "value": {
            "summary": "No appropriate action",
            "limitations": ["Insufficient certainty"],
        },
    }

    assert run["passed"] is False

    assert json.loads(json.dumps(report)) == report


def test_benchmark_serializes_processing_failure(
    monkeypatch,
):
    result = EvaluationRunResult(
        case_id="high_latency",
        investigation_seconds=3.0,
        error_stage="investigation",
        error_code="provider_error",
    )

    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        Mock(return_value=result),
    )

    report = run_benchmark(
        model=Mock(),
        model_name="test-model",
    )

    run = report["runs"][0]

    assert run["passed"] is False
    assert run["report"] is None
    assert run["plan"] is None
    assert run["score"] is None
    assert run["evidence"] == []
    assert run["planning_seconds"] is None
    assert run["error_stage"] == "investigation"
    assert run["error_code"] == "provider_error"


@pytest.fixture
def cli_harness(monkeypatch):
    settings = LLMSettings(
        groq_api_key="synthetic-test-key",
        _env_file=None,
    )

    settings_factory = Mock(return_value=settings)
    model = Mock()
    model_factory = Mock(return_value=model)

    report = {
        "schema_version": 1,
        "model": settings.model,
        "summary": {
            "total_runs": 7,
            "passed_runs": 7,
            "pass_rate": 1.0,
        },
    }

    benchmark_runner = Mock(return_value=report)

    monkeypatch.setattr(
        benchmark,
        "LLMSettings",
        settings_factory,
    )

    monkeypatch.setattr(
        benchmark,
        "create_llm",
        model_factory,
    )

    monkeypatch.setattr(
        benchmark,
        "run_benchmark",
        benchmark_runner,
    )

    return (
        settings,
        settings_factory,
        model,
        model_factory,
        benchmark_runner,
    )


@pytest.mark.parametrize(
    ("pass_rate", "exit_code"),
    [
        (1.0, 0),
        (0.5, 1),
    ],
)
def test_cli_writes_benchmark_report(
    tmp_path,
    cli_harness,
    pass_rate,
    exit_code,
):
    (
        settings,
        settings_factory,
        model,
        model_factory,
        runner,
    ) = cli_harness

    runner.return_value["summary"]["pass_rate"] = pass_rate

    output = tmp_path / "benchmark.json"

    result = main(
        [
            "--repetitions",
            "2",
            "--output",
            str(output),
        ],
    )

    assert result == exit_code

    settings_factory.assert_called_once_with()

    model_factory.assert_called_once_with(settings)

    runner.assert_called_once_with(
        model=model,
        model_name=settings.model,
        repetitions=2,
        case_delay_seconds=0,
        show_progress=True,
    )

    assert json.loads(output.read_text()) == (runner.return_value)

    assert "synthetic-test-key" not in output.read_text()


def test_cli_rejects_invalid_configuration(
    tmp_path,
    cli_harness,
    capsys,
):
    _, settings_factory, _, model_factory, runner = cli_harness

    settings_factory.side_effect = lambda: LLMSettings(
        groq_api_key="",
        _env_file=None,
    )

    output = tmp_path / "benchmark.json"

    assert (
        main(
            ["--output", str(output)],
        )
        == 2
    )

    assert not output.exists()

    model_factory.assert_not_called()
    runner.assert_not_called()

    assert "Benchmark configuration unavailable" in (capsys.readouterr().err)


def test_cli_handles_output_failure(
    tmp_path,
    cli_harness,
    capsys,
):
    output = tmp_path / "missing-directory" / "benchmark.json"

    assert (
        main(
            ["--output", str(output)],
        )
        == 2
    )

    assert not output.exists()

    assert "Unable to write benchmark report" in (capsys.readouterr().err)


def test_cli_rejects_invalid_repetitions(
    tmp_path,
    cli_harness,
):
    _, settings_factory, _, _, _ = cli_harness

    with pytest.raises(SystemExit) as captured:
        main(
            [
                "--repetitions",
                "0",
                "--output",
                str(tmp_path / "benchmark.json"),
            ],
        )

    assert captured.value.code == 2

    settings_factory.assert_not_called()


def test_evaluation_module_entrypoint(monkeypatch):
    entrypoint = Mock(return_value=0)

    monkeypatch.setattr(
        benchmark,
        "main",
        entrypoint,
    )

    monkeypatch.setattr(
        sys,
        "argv",
        ["app.evaluation"],
    )

    with pytest.raises(SystemExit) as captured:
        runpy.run_module(
            "app.evaluation",
            run_name="__main__",
        )

    assert captured.value.code == 0

    entrypoint.assert_called_once_with()


@pytest.mark.parametrize(
    "delay",
    [-1, 301, True, 1.5, "60"],
)
def test_benchmark_rejects_invalid_case_delay(delay):
    with pytest.raises(
        ValueError,
        match="Invalid benchmark case delay",
    ):
        run_benchmark(
            model=Mock(),
            model_name="test-model",
            case_delay_seconds=delay,
        )


@pytest.mark.parametrize(
    "delay",
    [0, 60],
)
def test_benchmark_paces_consecutive_cases(
    monkeypatch,
    successful_result,
    delay,
):
    events = []

    cases = load_evaluation_cases()

    def run_case(*, case, model):
        events.append(
            ("case", case.case_id),
        )

        return replace(
            successful_result,
            case_id=case.case_id,
        )

    def sleep(seconds):
        events.append(
            ("sleep", seconds),
        )

    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        run_case,
    )

    monkeypatch.setattr(
        benchmark,
        "sleep",
        sleep,
    )

    report = run_benchmark(
        model=Mock(),
        model_name="test-model",
        repetitions=2,
        case_delay_seconds=delay,
    )

    expected = []

    for index, case in enumerate(cases * 2):
        if index > 0 and delay:
            expected.append(
                ("sleep", delay),
            )

        expected.append(
            ("case", case.case_id),
        )

    assert events == expected

    assert report["summary"]["total_runs"] == 14

    assert report["case_delay_seconds"] == delay


def test_benchmark_serializes_sanitized_error_detail(
    monkeypatch,
):
    result = EvaluationRunResult(
        case_id="high_latency",
        investigation_seconds=0.25,
        error_stage="investigation",
        error_code="provider_error",
        error_detail="http_429",
    )

    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        Mock(return_value=result),
    )

    report = run_benchmark(
        model=Mock(),
        model_name="test-model",
    )

    assert report["runs"][0]["error_detail"] == "http_429"

    assert report["summary"]["error_detail_counts"] == {
        "investigation:http_429": 7,
    }


def test_cli_passes_case_delay(
    tmp_path,
    cli_harness,
):
    settings, _, model, _, runner = cli_harness

    output = tmp_path / "benchmark.json"

    assert (
        main(
            [
                "--output",
                str(output),
                "--repetitions",
                "2",
                "--case-delay-seconds",
                "60",
            ],
        )
        == 0
    )

    runner.assert_called_once_with(
        model=model,
        model_name=settings.model,
        repetitions=2,
        case_delay_seconds=60,
        show_progress=True,
    )


@pytest.mark.parametrize(
    "delay",
    ["-1", "301", "1.5"],
)
def test_cli_rejects_invalid_case_delay(
    tmp_path,
    cli_harness,
    delay,
):
    _, settings_factory, _, _, runner = cli_harness

    with pytest.raises(SystemExit) as captured:
        main(
            [
                "--output",
                str(tmp_path / "benchmark.json"),
                "--case-delay-seconds",
                delay,
            ],
        )

    assert captured.value.code == 2

    settings_factory.assert_not_called()

    runner.assert_not_called()


def test_benchmark_reports_case_progress(
    monkeypatch,
    successful_result,
    capsys,
):
    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        Mock(
            side_effect=lambda *, case, model: replace(
                successful_result,
                case_id=case.case_id,
            )
        ),
    )

    monkeypatch.setattr(
        benchmark,
        "sleep",
        Mock(),
    )

    run_benchmark(
        model=Mock(),
        model_name="test-model",
        repetitions=1,
        case_delay_seconds=60,
        show_progress=True,
    )

    output = capsys.readouterr().err

    for index, case in enumerate(
        load_evaluation_cases(),
        start=1,
    ):
        assert f"[{index}/7]" in output

        assert case.case_id in output

    assert output.count("PASS") == 7

    assert output.count("Pacing: 60 seconds") == 6


def test_benchmark_progress_is_disabled_by_default(
    monkeypatch,
    successful_result,
    capsys,
):
    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        Mock(return_value=successful_result),
    )

    run_benchmark(
        model=Mock(),
        model_name="test-model",
    )

    assert capsys.readouterr().err == ""


def test_benchmark_reports_failed_case_progress(
    monkeypatch,
    capsys,
):
    result = EvaluationRunResult(
        case_id="high_latency",
        investigation_seconds=0.25,
        error_stage="investigation",
        error_code="provider_error",
        error_detail="http_429",
    )

    monkeypatch.setattr(
        benchmark,
        "run_evaluation_case",
        Mock(return_value=result),
    )

    run_benchmark(
        model=Mock(),
        model_name="test-model",
        show_progress=True,
    )

    output = capsys.readouterr().err

    assert output.count("FAIL") == 7

    assert "http_429" in output
