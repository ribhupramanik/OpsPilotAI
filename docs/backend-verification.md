# OpsPilotAI — Backend Verification

## Overview

OpsPilotAI is an agentic DevOps and SRE intelligence system designed to detect operational incidents, investigate supporting evidence, propose constrained remediation plans, enforce human authorization and independently verify service recovery.

The backend separates probabilistic AI reasoning from deterministic execution and safety enforcement.

## Architecture

The application consists of three independently executable backend processes:

- **FastAPI server:** Incident retrieval, AI investigation, remediation planning, approval, execution and recovery history APIs.
- **Monitoring worker:** Periodic operational metric collection, incident detection, deduplication and correlated log evidence retrieval.
- **Recovery worker:** Automatic discovery and reconciliation of pending recovery executions using database-backed claims and bounded retry policies.

Supporting infrastructure includes PostgreSQL, Alembic, Prometheus, Loki, Alloy and a controlled demo API.

The investigation agent uses LangGraph and structured LLM outputs through Groq. The remediation planner operates within an explicitly permitted action catalogue.

## Automated Recovery

Following an approved conditional sandbox reset, the execution enters a pending recovery state.

The recovery worker independently verifies:

- Fault instance and generation identity.
- Service health endpoint availability.
- Prometheus target availability.
- Minimum recovery observation window.
- Metric freshness and sample sufficiency.
- Request throughput.
- Error rate.
- Request latency.

Recovery attempts use durable database-backed claims, bounded leases and immutable terminal history.

The worker does not replay state-changing remediation actions.

## Verification Results

Verification date: December 7, 2026.

| Test suite | Result |
|---|---|
| Default backend regression | 2,528 passed, 47 skipped |
| Backend statement coverage | 100% (4,214 statements) |
| Ruff formatting | 213 files |
| PostgreSQL integration | 40 passed |
| Autonomous monitoring integration | 1 passed |
| Live automated recovery integration | 1 passed |

The final backend regression was completed successfully after the integration-fixture corrections, with 2,528 passing tests, 47 skipped tests and 100% statement coverage across 4,214 statements.

Integration tests are opt-in and use isolated Docker projects and temporary database volumes.

## Live Operational Measurements

The Prometheus integration test exercised normal operation, elevated error rates, high latency, dependency failure and approved sandbox recovery.

| Scenario | Error rate | p95 latency | Throughput |
|---|---:|---:|---:|
| Normal baseline | 0.00% | 4.7 ms | 4.80 req/s |
| Elevated error rate | 50.68% | 4.7 ms | 4.87 req/s |
| High latency | 0.00% | 1,475 ms | 0.80 req/s |
| Dependency failure | 100.00% | 4.7 ms | 4.80 req/s |
| Verified recovery | 0.00% | 4.8 ms | 4.80 req/s |

Verified recovery demonstrated service availability of 1.0 and a minimum metric sample count of 12.

The containerized recovery worker automatically settled the pending execution and persisted its successful recovery attempt and verification evidence.

## Safety Properties Verified

- Human approval enforcement.
- Review fingerprint integrity.
- Stale authorization rejection.
- Fault context compatibility.
- Conditional reset generation binding.
- Durable reset intent persistence.
- Premature recovery verification rejection.
- Concurrent execution and recovery protections.
- Atomic recovery settlement.
- Duplicate completion rejection.
- Reset replay prevention.
- Terminal history preservation.
- Superseded recovery context rejection.

## Infrastructure Validation

The complete Docker Compose runtime successfully initialized the following services:

- API
- PostgreSQL
- Alembic migration service
- Demo API
- Prometheus
- Loki
- Alloy
- Monitoring worker
- Recovery worker

Database migrations completed successfully. API readiness confirmed database availability, both Prometheus targets were operational and Loki returned HTTP 200 after initialization.

## Runtime Configuration

The backend supports two validated service networking modes:

- `host`: Local Python development using published localhost ports.
- `compose`: Containerized development using internal Docker service names.

The monitoring and recovery workers operate independently of the HTTP API process.

## Limitations

The project is a controlled operational sandbox rather than a general-purpose production remediation platform.

The live recovery integration uses seeded investigation and approval records. It does not establish a fully live LLM-generated remediation lifecycle.

Recovery waiting, retry and failure-handling behavior is covered by deterministic tests. The live automated recovery integration verifies successful settlement after the observation window has matured.

The recovery worker processes candidates sequentially and maintains its pagination cursor in memory. Dedicated worker health checks and automatic container restart policies are not implemented in the current development runtime.

Statement coverage does not establish correctness for every possible operational condition.

LLM benchmark results, provider failures, evaluation methodology and evaluation limitations are documented separately in `docs/evaluation-benchmark.md`.

## Conclusion

The backend demonstrates evidence-grounded incident investigation, constrained AI remediation planning, human-authorized sandbox execution and independently verified automated recovery.

The next development phase is a React-based operator interface for interacting with these capabilities.