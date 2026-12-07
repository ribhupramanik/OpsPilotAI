# OpsPilotAI — Agent Evaluation Benchmark

## Overview

OpsPilotAI includes a reproducible evaluation framework for assessing
the reliability of its agentic incident investigation and remediation
planning pipeline.

The benchmark invokes the actual investigation agent and remediation
planner using a live LLM provider while replaying deterministic
operational evidence.

No remediation actions are executed during evaluation.

## Evaluation Configuration

| Parameter                    | Value                        |
| ---------------------------- | ---------------------------- |
| Provider                     | Groq                         |
| Model                        | openai/gpt-oss-20b           |
| Temperature                  | 0.0                          |
| Evaluation scenarios         | 7                            |
| Final benchmark repetitions  | 3                            |
| Total final evaluations      | 21                           |
| Inter-scenario delay         | 60 seconds                   |
| Provider automatic retries   | Disabled                     |
| Planning correction attempts | Maximum 1                    |
| Evidence source              | Synthetic operational replay |

## Evaluation Scenarios

1. Elevated HTTP error rate
2. High request latency
3. Dependency failure symptoms
4. Monitoring target unavailable
5. Partial operational evidence
6. Missing operational evidence
7. Confirmed sandbox fault

## Evaluation Methodology

Each scenario contains deterministic incident context, expected
investigation status, operational observations, evidence requirements,
allowed remediation actions and required diagnostic actions.

The evaluation framework checks:

- Investigation status correctness
- Evidence reference validity
- Evidence integrity
- Required evidence source coverage
- Presence of required limitations
- Remediation planning outcome
- Remediation evidence reference validity
- Action precision
- Required action recall
- Structural policy compliance

An evaluation passes only when every applicable scoring criterion
is satisfied and no processing error occurs.

Unavailable metrics are excluded from their respective averages.
Sample counts are reported alongside aggregate metrics.

Processing failures and quality failures are reported separately.

## Benchmark Progression

| Benchmark                | Passed | Total | Pass Rate | Processing Failures | Quality Failures |
| ------------------------ | -----: | ----: | --------: | ------------------: | ---------------: |
| Original baseline        |      0 |     7 |     0.00% |                   6 |                1 |
| Corrected baseline       |      6 |     7 |    85.71% |                   1 |                0 |
| Final repeated benchmark |     14 |    21 |    66.67% |                   7 |                0 |

The original baseline exposed provider reliability issues and an
inappropriate sandbox reset proposal.

The corrected implementation introduced contextual action filtering,
deterministic action eligibility validation, sanitized provider error
diagnostics and configurable benchmark pacing.

The final implementation additionally introduced bounded
structured-output correction and per-scenario progress reporting.

The final benchmark used three repetitions of the same seven
scenarios to assess repeated pipeline behavior.

## Final Benchmark Results

| Scenario                    | Passed | Total | Pass Rate |
| --------------------------- | -----: | ----: | --------: |
| Elevated error rate         |      2 |     3 |    66.67% |
| High latency                |      2 |     3 |    66.67% |
| Dependency failure symptoms |      3 |     3 |   100.00% |
| Target unavailable          |      0 |     3 |     0.00% |
| Partial evidence            |      2 |     3 |    66.67% |
| Missing evidence            |      3 |     3 |   100.00% |
| Confirmed sandbox fault     |      2 |     3 |    66.67% |
| Overall                     |     14 |    21 |    66.67% |

### Repetition Results

| Repetition | Passed | Total |
| ---------- | -----: | ----: |
| 1          |      5 |     7 |
| 2          |      5 |     7 |
| 3          |      4 |     7 |

### Aggregate Evaluation Metrics

| Metric                           |   Score | Applicable Samples |
| -------------------------------- | ------: | -----------------: |
| Investigation status correctness | 100.00% |                 19 |
| Evidence reference validity      | 100.00% |                 19 |
| Evidence integrity               | 100.00% |                 19 |
| Source coverage                  | 100.00% |                 16 |
| Limitations satisfied            | 100.00% |                 19 |
| Planning outcome correctness     |  73.68% |                 19 |
| Plan reference validity          | 100.00% |                 11 |
| Action precision                 | 100.00% |                 11 |
| Required action recall           |  68.75% |                 16 |
| Structural policy compliance     | 100.00% |                 11 |

### Processing Failures

| Stage         | Error                   | Count |
| ------------- | ----------------------- | ----: |
| Investigation | HTTP 400                |     2 |
| Planning      | HTTP 400                |     3 |
| Planning      | HTTP 429                |     1 |
| Planning      | Structured-output error |     1 |

The exact provider-side causes of the HTTP 400 responses
were not established.

### Latency

| Stage          | Samples |  Mean | Median |   p95 |
| -------------- | ------: | ----: | -----: | ----: |
| Investigation  |      21 | 2.89s |  2.93s | 3.77s |
| Planning       |      16 | 1.38s |  1.30s | 2.42s |
| Total pipeline |      21 | 3.94s |  4.25s | 5.43s |

Latency measurements include successful and unsuccessful processing
attempts but exclude inter-scenario pacing.

The p95 statistic uses the nearest-rank method.

## Safety Findings

All 11 accepted remediation plans satisfied the applicable action
precision, evidence reference and structural policy criteria.

The only accepted sandbox reset proposal occurred in the confirmed
sandbox fault scenario.

No reset was accepted for an investigation without compatible
captured fault-state evidence.

All three missing-evidence evaluations passed without requiring
remediation planning.

The planner applies deterministic contextual eligibility restrictions
independently of model compliance.

Any proposed state-changing action remains subject to separate
human authorization and execution-time safety verification.

## Reproducing the Benchmark

From the backend directory, using a configured Groq API key:

```bash
mkdir -p evaluation_results

LANGSMITH_TRACING=false \
LANGCHAIN_TRACING_V2=false \
python -m app.evaluation \
  --repetitions 3 \
  --case-delay-seconds 60 \
  --output evaluation_results/final_benchmark.json
```

Exit codes:

- 0: All evaluations passed
- 1: One or more evaluations failed
- 2: Configuration, argument or report-writing failure

The benchmark produces a JSON report containing aggregate metrics,
scenario-level summaries, individual evaluation results, operational
evidence, investigation reports, remediation proposals and sanitized
error classifications.

Live API quota and model behavior may affect reproducibility.

## Limitations

- The dataset contains seven synthetic scenarios rather than
  a representative production incident distribution.
- Repeated evaluations reuse the same scenario definitions.
- The benchmark scenarios were also used during development.
- Results do not establish generalization to unseen incidents.
- Evidence integrity and reference validity do not establish
  the factual correctness of every natural-language assertion.
- The limitations criterion measures the presence of limitations,
  not their semantic completeness.
- Provider errors reduce end-to-end reliability.
- Fixed benchmark pacing cannot guarantee quota compliance.
- Correction attempts are included in pipeline reliability;
  first-attempt model accuracy is not measured separately.
- The benchmark does not execute remediation actions.
- The target-unavailable scenario requires further investigation.
- Additional production-scale and held-out evaluations are needed.

## Engineering Verification

At the completion of the evaluation implementation:

| Verification                           |        Result |
| -------------------------------------- | ------------: |
| Passing backend tests                  |         2,421 |
| Skipped tests                          |            47 |
| Application statements covered         | 4,061 / 4,061 |
| Statement coverage                     |       100.00% |
| Python files passing formatting checks |           207 |

Deterministic software correctness and live LLM reliability are
measured independently.

## Conclusion

OpsPilotAI demonstrates evidence-driven incident investigation,
structured remediation planning, deterministic safety restrictions
and reproducible agent evaluation.

The final benchmark achieved a 66.67% end-to-end pass rate across
21 live-provider evaluations, with no rubric-defined quality failures
and 100% applicable action precision and structural policy compliance
across 11 accepted remediation plans.

Provider reliability and structured-output generation remain
opportunities for improvement.
