# OpsPilotAI

[![OpsPilotAI CI](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12.16-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165.0-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16.16-4169E1)
![Redis](https://img.shields.io/badge/Redis-8.2.11-DC382D)
![Prometheus](https://img.shields.io/badge/Prometheus-3.13.5-E6522C)
![Loki](https://img.shields.io/badge/Loki-3.6.20-F46800)
![Alloy](https://img.shields.io/badge/Alloy-1.22.0-F46800)
![Grafana](https://img.shields.io/badge/Grafana-13.3.2-F46800)
![Docker](https://img.shields.io/badge/Docker-Enabled-2496ED)
![Regular Tests](https://img.shields.io/badge/Regular%20Tests-2128-brightgreen)
![Coverage](https://img.shields.io/badge/Statement%20Coverage-100%25-brightgreen)
![Status](https://img.shields.io/badge/Status-In%20Development-orange)

## Overview

OpsPilotAI is an agentic DevOps and SRE intelligence system
designed to detect operational incidents, retrieve infrastructure
evidence, investigate potential root causes, propose remediation
plans, enforce human approval and independently verify recovery.

The system combines FastAPI, LangGraph, Groq, PostgreSQL,
Redis, Prometheus, Loki, Grafana Alloy, Grafana and Docker.

The backend implements persistent incident management,
evidence-based AI investigation, policy-controlled remediation
planning, human approval, conditional sandbox execution and
durable recovery reconciliation.

Development prioritizes reliability, explainability, human
oversight, transaction integrity and incremental test-driven
development.

Phases 1–6 are implemented and locally verified. Phase 7
will focus on operator-facing API integration and agent evaluation.

## Current Features

### Backend Foundation

- Modular FastAPI backend architecture.
- Centralized and validated application configuration.
- Application factory and lifecycle management.
- Structured JSON application logging.
- UUID-based request correlation.
- Concurrent request context isolation.
- HTTP request logging and execution duration tracking.
- Structured exception handling and failure correlation.
- Sensitive credential pattern redaction.
- Application startup and graceful shutdown logging.
- Independent liveness and dependency readiness endpoints.

### Database and Persistence

- PostgreSQL infrastructure with restricted database roles.
- SCRAM-SHA-256 database authentication.
- SQLAlchemy ORM and Psycopg database connectivity.
- Application-scoped database engine and connection pool.
- Request-scoped database session management.
- Transaction rollback and resource cleanup.
- Database outage detection and automatic connection recovery.
- Version-controlled Alembic migrations.
- Protected migration history in a dedicated PostgreSQL schema.
- Dedicated non-root Docker migration service.
- Persistent Incident domain model.
- Database-enforced incident severity and status constraints.

### Redis Infrastructure

- Password-protected Redis connectivity.
- Restricted Redis ACL permissions.
- Application-specific key namespace.
- Atomic set-if-not-exists operations.
- Key expiration support.
- Application-scoped Redis connection pool.
- Redis lifecycle and readiness integration.
- Redis outage detection and recovery.
- Internal Docker network communication without published Redis ports.

### Demo Application and Incident Simulation

- Independent FastAPI order-processing service.
- Isolated sandbox network.
- Authenticated fault-control interface.
- Deterministic HTTP 500 error-rate simulation.
- Controlled high-latency simulation.
- Simulated downstream dependency failures.
- Independent application liveness during incidents.
- Controlled application recovery.
- Automated containerized workload generation.
- Configurable request counts and inter-request intervals.
- HTTP response aggregation and transport failure handling.
- Machine-readable workload summaries.
- Workload credential isolation.

### Prometheus Observability

- Application-specific Prometheus metrics registry.
- HTTP request counters with normalized route labels.
- Request latency histograms.
- HTTP 5xx error-rate measurement.
- Request throughput measurement.
- P95 latency estimation through PromQL.
- Automated metric scraping every five seconds.
- Demo application and Prometheus self-monitoring.
- Persistent time-series storage.
- Configurable metric retention.
- Historical metric persistence across container recreation.
- Verified operational incident and recovery measurements.
- Disabled administrative and HTTP lifecycle APIs.
- Automated Prometheus integration testing.


### Loki and Alloy Log Aggregation

- Shared structured JSON formatter with service-specific identity.
- Correlated request logs with normalized paths, status, severity and duration.
- Optional rotating JSON Lines file output alongside stdout.
- Automatic file-based collection through Grafana Alloy.
- Original application timestamps preserved in Loki.
- LogQL filtering by HTTP status, severity, duration and request ID.
- Shared Docker log volume mounted read-only by the non-root collector.
- No Docker socket access or application credentials in the collector.
- End-to-end integration testing with real HTTP requests.

### Grafana and Full Infrastructure Integration

- Automatically provisioned Prometheus and Loki data sources.
- Version-controlled, read-only operational dashboard with five panels.
- Authenticated local Grafana access; anonymous access and public registration disabled.
- Real metric and log retrieval through the Grafana data source proxy.
- Browser-verified visualization of normal operation, elevated errors, high latency, simulated dependency failure and recovery.
- Simultaneous operation of eight long-running services with explicit database migrations.
- Verified control plane readiness before, during and after a simulated sandbox failure.
- Verified separate Docker network memberships for the control plane and sandbox.

### Infrastructure and Engineering

- Digest-pinned Docker images.
- Multi-stage Docker builds.
- Non-root container execution.
- Restricted Linux capabilities.
- Container CPU and memory limits.
- Docker Compose orchestration.
- Automated container health checks.
- Automated infrastructure smoke testing.
- Real PostgreSQL, Redis, demo workload, Prometheus, Loki/Alloy, and Grafana/full infrastructure integration tests.
- Pinned production and development dependencies.
- GitHub Actions continuous integration.
- Incremental test-driven development.
- Enforced 100% application statement coverage.

## Implemented Agentic Capabilities

### Incident Detection and Evidence Collection

- Typed Prometheus and Loki evidence retrieval.
- Automated operational incident classification.
- Persistent incident detection and deduplication.
- Severity escalation and historical incident preservation.
- Fault identity binding for sandbox investigations.

### Agentic Investigation

- LangGraph-powered multi-step investigation workflows.
- Provider-independent LLM integration with Groq.
- Structured hypotheses and evidence references.
- Bounded investigation tool usage.
- Persistent investigation reports and failure outcomes.

### Remediation Planning and Human Approval

- Restricted remediation action catalogue.
- Deterministic policy and risk evaluation.
- Evidence-linked remediation proposals.
- Human approval for state-changing actions.
- Review fingerprints protecting authorization integrity.

### Controlled Execution and Recovery

- Execution-time authorization revalidation.
- Mandatory diagnostic actions before state changes.
- Fault instance and generation binding.
- Fresh pre-reset operational evidence.
- Durable reset intention persisted before dispatch.
- Conditional sandbox fault reset.
- Persistent reset acknowledgement.
- Independent post-reset recovery verification.
- Transactional recovery attempt reservation.
- Durable worker claim tokens and fixed leases.
- Bounded retry scheduling and failure classification.
- Expired lease reconciliation.
- Concurrent worker ownership protection.
- Atomic execution and recovery attempt settlement.
- Duplicate execution and reset replay prevention.
- Immutable settled recovery attempt records, with deletion and truncation protection.
- Conservative rejection of interrupted executions without
  persisted reset acknowledgement.

## Planned Capabilities

- Operator-facing execution and recovery APIs.
- Recovery scheduling integration with the operational runtime.
- Agent evaluation and benchmarking.
- Incident and remediation timelines.
- React-based operator dashboard.
- Deployment and portfolio demonstration.

## Technology Stack

### Currently Implemented

| Component | Technology |
| -------------------------------- | ----------------- |
| Programming Language | Python 3.12.16 |
| Backend Framework | FastAPI 0.165.0 |
| ASGI Server | Uvicorn 0.54.0 |
| Database | PostgreSQL 16.16 |
| ORM | SQLAlchemy 2.0.58 |
| Database Driver | Psycopg 3.3.9 |
| Database Migrations | Alembic 1.20.1 |
| Temporary State and Coordination | Redis 8.2.11 |
| Redis Client | redis-py 8.2.0 |
| Configuration | Pydantic Settings |
| Validation | Pydantic |
| Testing | Pytest |
| Test Coverage | Pytest-cov |
| Linting and Formatting | Ruff |
| Containerization | Docker |
| Container Orchestration | Docker Compose |
| Continuous Integration | GitHub Actions |
| Metrics Collection | Prometheus 3.13.5 |
| Metrics Instrumentation | prometheus-client 0.26.0 |
| Time-Series Query Language | PromQL |
| Workload Generation | Python Standard Library |
| Log Aggregation | Loki 3.6.20 |
| Log Collection | Grafana Alloy v1.22.0 |
| Log Query Language | LogQL |
| Infrastructure Visualization | Grafana OSS 13.3.2 |

### AI and Agentic Technologies

| Component | Technology |
| --- | --- |
| Agentic Workflow | LangGraph |
| LLM Integration | Groq / Provider-independent LLM interface |
| Structured Validation | Pydantic |
| Planned Frontend | React and Vite |

## System Architecture

### Current Infrastructure

```mermaid
flowchart TD
    CLIENT[API Client]

    subgraph CONTROL[Control Plane Network]
        API[FastAPI Backend]
        LOG[Structured JSON Logging]
        PG[(PostgreSQL)]
        REDIS[(Redis)]
        MIGRATE[Alembic Migration Service]
        DATA[Application Schema]
        HISTORY[Protected Migration History]
        INCIDENT[Incident Records]
        STATE[Temporary State and Coordination]

        API --> LOG
        API --> PG
        API --> REDIS
        MIGRATE --> PG
        PG --> DATA
        PG --> HISTORY
        DATA --> INCIDENT
        REDIS --> STATE
    end

    subgraph SANDBOX[Sandbox Network]
        WORKLOAD[Automated Workload Generator]
        DEMO[Demo Order API]
        FAULTS[Authenticated Fault Controller]
        METRICS[Request Counters and Latency Histograms]
        PROM[Prometheus]
        TSDB[(Time-Series Storage)]
        FILES[(Rotating JSON Log Volume)]
        ALLOY[Grafana Alloy]
        LOKI[Loki]
        LOGSTORE[(Loki Log Storage)]
        GRAFANA[Grafana Operational Dashboard]
        GRAFSTORE[(Grafana Data)]

        WORKLOAD --> DEMO
        FAULTS --> DEMO
        DEMO --> METRICS
        PROM -->|Scrape every 5 seconds| METRICS
        PROM --> TSDB
        DEMO --> FILES
        FILES -->|Read-only file collection| ALLOY
        ALLOY -->|Push logs| LOKI
        LOKI --> LOGSTORE
        GRAFANA -->|PromQL queries| PROM
        GRAFANA -->|LogQL queries| LOKI
        GRAFANA --> GRAFSTORE
    end

    CLIENT --> API
    OPERATOR[Local Operator] --> FAULTS
    OPERATOR --> PROM
    OPERATOR --> LOKI
    OPERATOR --> GRAFANA
```

PostgreSQL provides durable application persistence, while Redis provides temporary state and coordination primitives.

The FastAPI application and migration service use independent database credentials. The eight long-running services were verified together with the one-shot Alembic migration service. Programmatic evidence retrieval is implemented in the backend. Grafana independently visualizes both evidence sources from within the sandbox.

### Incident Investigation and Recovery Workflow

```mermaid
flowchart TD
    A[Incident Detection] --> B[Evidence Collection]
    B --> C[Agentic Investigation]
    C --> D[Root Cause Analysis]
    D --> E[Remediation Planning]
    E --> F{Human Approval}
    F -->|Approved| G[Controlled Execution]
    F -->|Rejected| H[Manual Review]
    G --> I[Recovery Verification]
    I --> J[Incident Report]
```

The backend implements investigation, remediation planning, approval, controlled execution and recovery verification. Operator-facing execution APIs and incident timelines remain planned.

## Project Structure

Key files and directories:

```text
OpsPilotAI/
├── .github/
│   └── workflows/
│       └── ci.yml
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   ├── incidents/
│   │   ├── monitoring/
│   │   ├── observability/
│   │   ├── remediation/
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   │   ├── health.py
│   │   │   │   ├── readiness.py
│   │   │   │   ├── incidents.py
│   │   │   │   ├── investigations.py
│   │   │   │   ├── remediation.py
│   │   │   │   └── approvals.py
│   │   │   ├── dependencies.py
│   │   │   └── router.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── database.py
│   │   │   ├── database_config.py
│   │   │   ├── migration_config.py
│   │   │   ├── redis.py
│   │   │   ├── redis_config.py
│   │   │   ├── logging.py
│   │   │   ├── log_sanitization.py
│   │   │   └── request_context.py
│   │   ├── demo/
│   │   │   ├── __init__.py
│   │   │   ├── __main__.py
│   │   │   ├── faults.py
│   │   │   ├── main.py
│   │   │   ├── metrics.py
│   │   │   ├── runtime.py
│   │   │   └── workload.py
│   │   ├── middleware/
│   │   │   ├── http_logging.py
│   │   │   └── request_id.py
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   ├── base.py
│   │   │   ├── incident.py
│   │   │   ├── investigation.py
│   │   │   ├── remediation.py
│   │   │   ├── remediation_approval.py
│   │   │   ├── remediation_execution.py
│   │   │   ├── remediation_reset_intent.py
│   │   │   └── remediation_recovery_attempt.py
│   │   ├── schemas/
│   │   │   └── health.py
│   │   └── main.py
│   ├── migrations/
│   │   ├── versions/
│   │   │   ├── 0001_create_incidents.py
│   │   │   └── ...
│   │   ├── env.py
│   │   └── script.py.mako
│   ├── tests/
│   │   ├── test_demo_application.py
│   │   ├── test_demo_faults.py
│   │   ├── test_demo_workload.py
│   │   ├── test_demo_metrics.py
│   │   ├── test_demo_logging.py
│   │   ├── test_demo_runtime.py
│   │   ├── test_demo_integration.py
│   │   ├── test_prometheus_integration.py
│   │   ├── test_loki_integration.py
│   │   ├── test_grafana_integration.py
│   │   └── ...
│   ├── alembic.ini
│   ├── .dockerignore
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── requirements-dev.txt
├── infrastructure/
│   ├── postgres/
│   │   └── init/
│   │       └── 01-create-roles.sh
│   ├── prometheus/
│   │   └── prometheus.yml
│   ├── loki/
│   │   └── loki.yml
│   ├── alloy/
│   │   └── config.alloy
│   └── grafana/
│       ├── dashboards/
│       │   └── operational-overview.json
│       └── provisioning/
│           ├── dashboards/
│           │   └── dashboards.yml
│           └── datasources/
│               └── datasources.yml
├── scripts/
│   ├── container_smoke_test.py
│   └── database_smoke_test.py
├── .env.example
├── .gitignore
├── compose.yaml
├── compose.database.yaml
├── compose.migrations.yaml
├── compose.redis.yaml
├── compose.demo.yaml
├── compose.prometheus.yaml
├── compose.loki.yaml
├── compose.alloy.yaml
├── compose.grafana.yaml
└── README.md
```

## Getting Started

### Prerequisites

- Python 3.12.16
- Git
- Docker Engine or Docker Desktop
- Docker Compose with support for `--wait`

### Clone the Repository

```bash
git clone https://github.com/ribhupramanik/OpsPilotAI.git
cd OpsPilotAI
```

## Local Development

### Create a Virtual Environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

### Install Dependencies

```bash
python -m pip install -r backend/requirements-dev.txt
python -m pip check
```

### Configure Environment Variables

Create a local environment file if one does not already exist:

```bash
test -f .env || cp .env.example .env
```

#### Application Configuration

| Variable | Default |
| --------------------------- | ----------- |
| `OPSPILOT_APP_NAME` | OpsPilot AI |
| `OPSPILOT_APP_VERSION` | 0.1.0 |
| `OPSPILOT_ENVIRONMENT` | development |
| `OPSPILOT_DEBUG` | false |
| `OPSPILOT_LOG_LEVEL` | INFO |
| `OPSPILOT_DATABASE_ENABLED` | false |
| `OPSPILOT_REDIS_ENABLED` | false |

#### PostgreSQL Configuration

| Variable | Default |
| ------------------------------------- | ----------------------------------- |
| `OPSPILOT_POSTGRES_HOST` | 127.0.0.1 |
| `OPSPILOT_POSTGRES_PORT` | 5433 |
| `OPSPILOT_POSTGRES_DATABASE` | opspilot |
| `OPSPILOT_POSTGRES_USERNAME` | opspilot_app |
| `OPSPILOT_POSTGRES_PASSWORD` | Required for infrastructure startup |
| `OPSPILOT_POSTGRES_MIGRATOR_PASSWORD` | Required for migrations |
| `OPSPILOT_POSTGRES_APP_PASSWORD` | Required for database connectivity |

#### Redis Configuration

| Variable | Default |
| ------------------------- | ------------------------------ |
| `OPSPILOT_REDIS_HOST` | 127.0.0.1 |
| `OPSPILOT_REDIS_PORT` | 6379 |
| `OPSPILOT_REDIS_PASSWORD` | Required when Redis is enabled |

The default standalone API does not require PostgreSQL or Redis credentials.

Actual credentials must never be committed to version control.

The Redis Docker service does not publish a host port. Its Compose configuration automatically supplies the internal hostname and port to the API container.

#### Demo Application Configuration

| Variable | Default |
| --- | --- |
| `OPSPILOT_DEMO_FAULT_TOKEN` | Empty (fault control disabled) |
| `OPSPILOT_DEMO_LOG_FILE` | Empty (stdout only); set automatically by `compose.alloy.yaml` |

The fault-control token enables authenticated configuration of
controlled operational failures.

The demo application and workload generator do not require
PostgreSQL or Redis credentials.

The workload generator does not receive the fault-control token.
Actual fault-control tokens must never be committed to version control.

When the Alloy overlay is enabled, the demo writes to `/var/log/opspilot/demo-api.jsonl` in a shared volume. Without the overlay, optional file output requires an existing writable parent directory. The demo runtime uses the configured log level (INFO by default) and the `demo-api` service identity.

#### Grafana Configuration

| Variable | Default |
| --- | --- |
| `OPSPILOT_GRAFANA_ADMIN_PASSWORD` | Required when using the Grafana overlay |

Grafana uses the `admin` account for initial setup. Configure a strong, unique password in the local `.env` file or shell environment. The password initializes a fresh Grafana database; changing the variable alone does not reset an existing administrator password. Retain the original credentials for persistent deployments, and never commit them.

#### Agent and Operator Configuration

| Variable | Default or Requirement |
| --- | --- |
| `GROQ_API_KEY` | Required for live LLM calls |
| `OPSPILOT_LLM_MODEL` | openai/gpt-oss-20b |
| `OPSPILOT_LLM_TIMEOUT_SECONDS` | 30 |
| `OPSPILOT_LLM_MAX_TOKENS` | 4096 |
| `OPSPILOT_MONITOR_INTERVAL_SECONDS` | 15 |
| `OPSPILOT_MONITOR_HTTP_TIMEOUT_SECONDS` | 5 |
| `OPSPILOT_OPERATOR_TOKEN` | Required for protected operator endpoints |
| `OPSPILOT_OPERATOR_REVIEWER_ID` | Required operator identity |

Generate a strong operator token locally:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(48))'
```

Store the token securely in the local environment or `.env` file.
Set `OPSPILOT_OPERATOR_REVIEWER_ID` to the intended operator identity.
Protected API requests use `Authorization: Bearer <operator-token>`.

The local backend must have `OPSPILOT_DATABASE_ENABLED=true` and
valid database application credentials to use persisted incident,
investigation, remediation and approval endpoints. The default
standalone API only provides its foundation functionality without
a configured database.

Actual Groq keys and operator tokens must never be committed.

### Start the Development Server

```bash
cd backend

python -m uvicorn app.main:app --reload --port 8000 --no-access-log
```

The application is available at:

- Health endpoint: http://127.0.0.1:8000/health
- Readiness endpoint: http://127.0.0.1:8000/ready
- Swagger documentation: http://127.0.0.1:8000/docs
- OpenAPI schema: http://127.0.0.1:8000/openapi.json

The standalone API remains live without configured infrastructure, but readiness returns HTTP 503 until PostgreSQL connectivity is configured and available.

### Start Incident Monitoring

With PostgreSQL migrations applied, Prometheus and Loki running
on their local host ports, and valid database application credentials
configured, run the monitoring process from the backend directory:

```bash
python -m app.monitoring
```

The monitor periodically retrieves operational metrics and
persists detected incidents. Recovery reconciliation is not
automatically scheduled by this process.

## Running with Docker

### Compose Configuration

| File | Responsibility |
| ------------------------- | --------------------------------------------------- |
| `compose.yaml` | Base FastAPI application |
| `compose.database.yaml` | PostgreSQL infrastructure |
| `compose.migrations.yaml` | One-shot database migration service |
| `compose.redis.yaml` | Redis infrastructure and application connectivity |
| `compose.demo.yaml` | Isolated demo API and automated workload generation |
| `compose.prometheus.yaml` | Prometheus metric collection and persistent storage |
| `compose.loki.yaml` | Loki log ingestion, querying and storage |
| `compose.alloy.yaml` | File-based log collection and shared demo log volume |
| `compose.grafana.yaml` | Authenticated dashboard, data source provisioning and persistent Grafana storage |

### Standalone Application

```bash
docker compose up -d --build --wait
```

The containerized application is available at:

- Health endpoint: http://127.0.0.1:8001/health
- Readiness endpoint: http://127.0.0.1:8001/ready
- Swagger documentation: http://127.0.0.1:8001/docs
- OpenAPI schema: http://127.0.0.1:8001/openapi.json

### Container Status and Logs

```bash
docker compose ps
docker compose logs -f api
```

### Stop the Standalone Application

```bash
docker compose down
```

### Control Plane Infrastructure Startup

The following deployment procedure requires valid, non-empty credentials configured in the environment or local `.env` file.

Required credentials:

- `OPSPILOT_POSTGRES_PASSWORD`
- `OPSPILOT_POSTGRES_MIGRATOR_PASSWORD`
- `OPSPILOT_POSTGRES_APP_PASSWORD`
- `OPSPILOT_REDIS_PASSWORD`

The three PostgreSQL passwords must be distinct. Redis should also use an independent password.

Existing PostgreSQL volumes must retain their original valid credentials.

#### 1. Start PostgreSQL and Redis

```bash
docker compose \
  -f compose.yaml \
  -f compose.database.yaml \
  -f compose.redis.yaml \
  up -d --wait postgres redis
```

#### 2. Apply Database Migrations

```bash
docker compose \
  -f compose.yaml \
  -f compose.database.yaml \
  -f compose.redis.yaml \
  -f compose.migrations.yaml \
  run --rm --build --no-deps migrate
```

#### 3. Verify the Migration Revision

```bash
docker compose \
  -f compose.yaml \
  -f compose.database.yaml \
  -f compose.redis.yaml \
  -f compose.migrations.yaml \
  run --rm --no-deps migrate current
```

The current expected revision is `0009_recovery_attempts (head)`.

Do not continue the deployment if a migration command fails.

#### 4. Start the API

```bash
docker compose \
  -f compose.yaml \
  -f compose.database.yaml \
  -f compose.redis.yaml \
  up -d --build --wait api
```

#### 5. Verify Application Readiness

```bash
curl -fsS http://127.0.0.1:8001/ready
```

Expected response:

```json
{
  "status": "ready",
  "service": "opspilot-api",
  "database": "available",
  "redis": "available"
}
```

#### Stop the Control Plane Infrastructure

```bash
docker compose \
  -f compose.yaml \
  -f compose.database.yaml \
  -f compose.redis.yaml \
  -f compose.migrations.yaml \
  down
```

The PostgreSQL data volume is retained.

Do not use `down --volumes` against a persistent deployment unless permanent data deletion is explicitly intended.

### Running the Observability Sandbox

The demo application, Prometheus, Loki, Alloy and Grafana can be started independently
of the PostgreSQL and Redis control plane. Both the observability sandbox and
simultaneous full infrastructure deployment have been verified locally.

Ensure ports 8002, 9090, 3100 and 3000 are available. Configure `OPSPILOT_GRAFANA_ADMIN_PASSWORD` before starting. For a new deployment only, a password can be generated with `python -c 'import secrets; print(secrets.token_hex(32))'` and saved securely in the local `.env` file. Reuse the existing credentials for an existing Grafana volume.

Fault simulation is disabled by default. To enable it, set a non-empty `OPSPILOT_DEMO_FAULT_TOKEN` in your local `.env` file or export it in your shell before starting the sandbox. For a temporary token in the current shell:

```bash
export OPSPILOT_DEMO_FAULT_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

From the project root:

```bash
docker compose \
  --project-name opspilot-observability \
  -f compose.yaml \
  -f compose.demo.yaml \
  -f compose.prometheus.yaml \
  -f compose.loki.yaml \
  -f compose.alloy.yaml \
  -f compose.grafana.yaml \
  up -d --build --wait demo-api prometheus loki alloy grafana
```

Available endpoints:

- Demo API health: http://127.0.0.1:8002/health
- Sample order: http://127.0.0.1:8002/orders/1001
- Application metrics: http://127.0.0.1:8002/metrics
- Prometheus UI: http://127.0.0.1:9090
- Prometheus scrape targets: http://127.0.0.1:9090/targets
- Loki readiness: http://127.0.0.1:3100/ready
- Loki log query API: http://127.0.0.1:3100/loki/api/v1/query_range
- Grafana: http://127.0.0.1:3000
- Operational dashboard: http://127.0.0.1:3000/d/opspilot-operational-overview

Loki readiness is verified through its HTTP endpoint. A running container alone is not proof that log collection is ready. Alloy has no published host port.

```bash
curl -fsS http://127.0.0.1:3100/ready
```

If Loki is not yet ready, repeat the readiness check before querying. Allow time for Alloy to forward the generated logs.

Check Grafana readiness:

```bash
curl -fsS http://127.0.0.1:3000/api/health
```

After the Grafana database reports `ok`, log in with `admin` and your configured password. Open the provisioned dashboard and select the last 15 minutes with a five-second refresh interval. Generate workload traffic to populate all panels. No manual data source or dashboard creation is required.

### Generate Automated Workload

```bash
docker compose \
  --project-name opspilot-observability \
  -f compose.yaml \
  -f compose.demo.yaml \
  -f compose.prometheus.yaml \
  -f compose.loki.yaml \
  -f compose.alloy.yaml \
  -f compose.grafana.yaml \
  --profile workload \
  run --rm -T --no-deps demo-workload \
  python -m app.demo --requests 400 --interval 0.25
```

The example uses enough sequential requests to populate a one-minute rate window during normal operation. The workload generator submits controlled requests to the demo application and produces a JSON summary containing request counts, HTTP response codes, and transport failures.

### Simulate an Incident

With a fault-control token exported in the current shell and configured in the running demo API, enable the controlled HTTP 500 error-rate mode:

```bash
curl -fsS -X POST http://127.0.0.1:8002/internal/faults \
  -H "X-Demo-Fault-Token: $OPSPILOT_DEMO_FAULT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"mode":"error_rate"}'
```

Run the workload command again to generate incident traffic. To simulate latency or dependency failure, use `high_latency` or `dependency_failure` instead.

Restore normal operation:

```bash
curl -fsS -X POST http://127.0.0.1:8002/internal/faults \
  -H "X-Demo-Fault-Token: $OPSPILOT_DEMO_FAULT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"mode":"normal"}'
```

The fault token is for the local demo sandbox only. Do not share it or commit it to version control.

### Stop the Observability Sandbox

```bash
docker compose \
  --project-name opspilot-observability \
  -f compose.yaml \
  -f compose.demo.yaml \
  -f compose.prometheus.yaml \
  -f compose.loki.yaml \
  -f compose.alloy.yaml \
  -f compose.grafana.yaml \
  down
```

The Prometheus time-series, Loki data, shared demo log and Grafana data volumes are retained.
Alloy read-position state is temporary and is not retained across container restarts.

Do not use `down --volumes` unless permanent deletion of historical
metrics, logs and Grafana data is explicitly intended.

### Run the Complete Infrastructure

Use this alternative to the separate control plane and observability startup procedures. Stop any conflicting preview or standalone deployments first using their original project names and Compose files. Do not delete persistent volumes.

Configure all four PostgreSQL/Redis credential variables listed above and `OPSPILOT_GRAFANA_ADMIN_PASSWORD` in the local `.env` file or shell. Configure `OPSPILOT_DEMO_FAULT_TOKEN` if fault simulation is required. Keep credentials consistent with existing volumes.

Ensure ports 5433, 8001, 8002, 9090, 3100 and 3000 are available. From the project root in a Bash or Zsh session:

```bash
dc_full() {
  docker compose \
    --project-name opspilot-full \
    -f compose.yaml \
    -f compose.database.yaml \
    -f compose.redis.yaml \
    -f compose.migrations.yaml \
    -f compose.demo.yaml \
    -f compose.prometheus.yaml \
    -f compose.loki.yaml \
    -f compose.alloy.yaml \
    -f compose.grafana.yaml \
    "$@"
}

dc_full config --quiet
dc_full up -d --wait postgres redis
dc_full run --rm --build --no-deps -T --interactive=false migrate
dc_full run --rm --no-deps -T --interactive=false migrate current
```

Confirm that the migrations succeed and the revision is `0009_recovery_attempts (head)` before continuing.

```bash
dc_full up -d --build --wait api demo-api prometheus loki alloy grafana
dc_full ps
curl -fsS http://127.0.0.1:8001/ready
curl -fsS http://127.0.0.1:8002/health
curl -fsS http://127.0.0.1:9090/-/ready
curl -fsS http://127.0.0.1:3100/ready
curl -fsS http://127.0.0.1:3000/api/health
```

Repeat any readiness checks that are not yet successful before generating traffic. The control plane readiness response should report both PostgreSQL and Redis as available.

The same workload and fault-control interface can be used with this deployment. Run workload traffic through the full Compose project instead of the separate observability project:

```bash
dc_full --profile workload run --rm -T --no-deps demo-workload \
  python -m app.demo --requests 400 --interval 0.25
```

To stop the full deployment, use the same helper (redefine it if using a new shell):

```bash
dc_full down
```

Named persistent volumes are retained. The test suite uses separate, uniquely named projects and deletes only its own temporary resources.

## Container Security

The backend container uses:

- Digest-pinned Python base image.
- Multi-stage Docker builds.
- Dedicated non-root runtime user.
- Restricted Linux capabilities.
- Privilege escalation protection.
- Localhost-only published API ports.
- Structured JSON application logging.
- Credential pattern redaction.
- Container log rotation.
- HTTP-based health checks.

The infrastructure uses separate application and migration identities to restrict database privileges.

PostgreSQL and Redis communicate with the API through the dedicated control plane network.

The demo API and its observability services use the sandbox network. Alloy runs as UID/GID 10001 with a read-only root filesystem, a temporary writable filesystem and a read-only shared log mount. It does not receive the Docker socket or fault-control credentials. Loki is configured with a non-root user and restricted capabilities, but its root filesystem is not configured read-only. Grafana runs as UID/GID 472, uses read-only provisioning and dashboard mounts, requires authentication and has no Docker socket mount. Grafana’s root filesystem is not configured read-only. Published ports bind to the host loopback interface. Separate Docker network membership was verified in the full infrastructure test; this is not a comprehensive network penetration test.

## PostgreSQL Infrastructure

OpsPilotAI uses PostgreSQL 16.16 for durable control plane persistence.

### Database Configuration

| Property | Value |
| ------------------ | ------------------- |
| Database | opspilot |
| Application Schema | opspilot |
| Migration Schema | opspilot_migrations |
| Docker Hostname | postgres |
| Internal Port | 5432 |
| Local Host Port | 5433 |
| Host Binding | 127.0.0.1 |
| Authentication | SCRAM-SHA-256 |
| Memory Limit | 512 MiB |
| CPU Limit | 1 CPU |
| Shared Memory | 128 MiB |

### Database Roles

| Role | Responsibility |
| ------------------- | ------------------------------------------ |
| `opspilot_admin` | Database initialization and administration |
| `opspilot_migrator` | Schema ownership and database migrations |
| `opspilot_app` | Restricted application data access |

The application role has restricted data access and cannot perform administrative operations or modify the application schema. Table constraints and triggers further restrict mutations, including changes to settled recovery attempts and deletion of recovery history.

The API does not receive administrator or migration credentials.

PostgreSQL initialization scripts establish role separation, schema ownership, and default table and sequence privileges.

### Database Integration

OpsPilotAI uses SQLAlchemy and Psycopg for synchronous database connectivity.

The integration provides:

- Application-scoped database engine.
- Connection pool reuse.
- Request-scoped database sessions through FastAPI dependency injection.
- Explicit transaction commits.
- Automatic rollback on exceptions.
- Session cleanup and engine disposal.
- Environment-driven database activation.
- Restricted application-role authentication.
- Database outage detection and recovery without restarting the API.

## Database Migrations

OpsPilotAI uses Alembic 1.20.1 for version-controlled database migrations.

The migration infrastructure provides:

- Shared SQLAlchemy declarative ORM metadata.
- Deterministic database constraint and index naming.
- Independent migration credentials.
- Protected migration version history.
- Offline PostgreSQL SQL generation.
- Verified upgrade, downgrade, and re-upgrade operations.
- ORM-to-database schema comparison.
- Dedicated non-root Docker migration service.

### Database Schema Separation

| Schema | Purpose |
| --------------------- | ----------------------------------- |
| `opspilot` | Application data and ORM models |
| `opspilot_migrations` | Protected Alembic migration history |

The runtime application cannot access or modify the migration history schema.

Database migrations are executed explicitly using `opspilot_migrator` rather than automatically during application startup.

### Initial Incident Model

The following describes the initial migration, not the complete current incident schema. Subsequent migrations extend incident tracking and add investigation, remediation, approval, execution, reset intent and recovery attempt records.

The initial migration, `0001_create_incidents`, creates the `opspilot.incidents` table.

| Field | Database Type | Description |
| ------------ | ------------- | ------------------------- |
| id | UUID | Primary key |
| title | VARCHAR(255) | Incident title |
| description | TEXT | Optional incident details |
| service_name | VARCHAR(100) | Affected service |
| severity | VARCHAR(20) | Incident severity |
| status | VARCHAR(20) | Incident lifecycle status |
| created_at | TIMESTAMPTZ | Creation timestamp |

Supported severity levels:

- low
- medium
- high
- critical

Supported lifecycle statuses:

- open
- investigating
- resolved

Database check constraints enforce the supported severity and status values.

New incidents receive an ORM-generated UUID, a database-generated creation timestamp, and a default status of `open`.

Indexes support queries by service and status, and chronological incident retrieval.

The Incident ORM model, incident detection, incident retrieval and agentic investigation workflows are implemented.

### Offline Migration Inspection

From the backend directory:

```bash
python -m alembic history
python -m alembic heads
python -m alembic upgrade head --sql
```

These commands inspect migration history and generate migration SQL without applying schema changes.

### Existing Database Volumes

PostgreSQL initialization scripts run only when a fresh data directory is initialized.

Existing database volumes created before the migration schema was introduced require one-time administrator provisioning.

After reviewing the target database and taking appropriate backups, an authenticated PostgreSQL administrator can execute the following SQL through a PostgreSQL client:

```sql
BEGIN;

CREATE SCHEMA IF NOT EXISTS opspilot_migrations
    AUTHORIZATION opspilot_migrator;

DO $check$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_namespace
        WHERE nspname = 'opspilot_migrations'
        AND pg_get_userbyid(nspowner) = 'opspilot_migrator'
    ) THEN
        RAISE EXCEPTION 'Unexpected migration schema ownership';
    END IF;
END
$check$;

REVOKE ALL ON SCHEMA opspilot_migrations FROM PUBLIC;

REVOKE ALL ON SCHEMA opspilot_migrations FROM opspilot_app;

COMMIT;
```

This provisioning procedure is intended for older volumes that already have the required database roles. Review existing privileges before using it.

It has not yet been integration-tested against previously initialized persistent volumes.

## Redis Infrastructure

OpsPilotAI uses Redis 8.2.11 and redis-py 8.2.0 for temporary operational state and future agent coordination.

Redis will support future workflows involving:

- Incident deduplication.
- Temporary investigation state.
- Distributed execution locks.
- Background task coordination.
- Expiring operational state.

PostgreSQL remains the durable source of truth.

### Redis Configuration

| Property | Value |
| ---------------------- | ---------------------- |
| Redis Version | 8.2.11 Alpine |
| Docker Hostname | redis |
| Internal Port | 6379 |
| Published Host Port | None |
| Authentication | Password-protected ACL |
| Key Namespace | `opspilot:*` |
| Container Memory Limit | 256 MiB |
| Redis Maximum Memory | 96 MiB |
| CPU Limit | 0.5 CPU |
| Eviction Policy | noeviction |
| RDB Persistence | Disabled |
| AOF Persistence | Disabled |
| Connection Pool Limit | 10 |
| Socket Connect Timeout | 2 seconds |
| Socket Timeout | 2 seconds |

### Redis Security

- Digest-pinned multi-architecture Docker image.
- Password-protected authentication using Redis ACLs.
- Restricted application key namespace.
- Administrative and dangerous command-category restrictions.
- Non-root execution.
- Read-only container filesystem.
- Temporary memory-backed storage.
- No published Redis ports.
- Dedicated control plane network.
- Authenticated container health checks.

The `noeviction` policy prevents Redis from automatically evicting coordination keys when its configured memory limit is reached.

### Application Integration

Redis is optionally enabled through `OPSPILOT_REDIS_ENABLED`.

The FastAPI lifespan manages Redis client creation, connection pool reuse, and resource cleanup.

When enabled, Redis connectivity is included in the application readiness check.

If Redis becomes unavailable:

- `/ready` returns HTTP 503.
- `/health` continues returning HTTP 200.
- PostgreSQL connectivity remains independently monitored.

Redis recovery restores application readiness without requiring an API restart.

### Verified Redis Operations

Automated integration tests verify:

- Authenticated connectivity.
- Missing and incorrect credential rejection.
- Key namespace restrictions.
- Administrative command restrictions.
- Redis write and read operations.
- Key expiration configuration.
- Atomic set-if-not-exists operations.
- Non-root container execution.
- Absence of published Redis ports.
- Combined PostgreSQL and Redis connectivity.
- Redis outage detection and recovery.

## Demo Application and Controlled Incident Simulation

OpsPilotAI includes an isolated FastAPI order-processing service that provides a reproducible operational environment for incident detection, investigation, and recovery verification.

The demo application runs independently of the control plane and does not receive PostgreSQL or Redis credentials.

### Supported Operational Modes

| Mode | Behaviour |
| -------------------- | ----------------------------------------------- |
| `normal` | Successful order processing |
| `error_rate` | Deterministic 50% HTTP 500 error rate |
| `high_latency` | Artificial one-second response delay |
| `dependency_failure` | Simulated downstream failure returning HTTP 503 |

Fault configuration is protected through a dedicated operator token and is disabled when no token is configured.

Application liveness remains independent of injected operational failures.

### Automated Workload Generation

A dedicated workload container generates repeated HTTP requests against the demo service.

The workload generator supports configurable request counts and inter-request intervals, HTTP status aggregation, transport failure handling, and machine-readable JSON summaries.

The generator operates within the sandbox network and does not receive fault-control or control plane credentials.

### Infrastructure Configuration

| Property | Value |
| ------------------------------ | ------------- |
| Demo Service | demo-api |
| Workload Service | demo-workload |
| Demo Host Port | 8002 |
| Network | sandbox |
| Demo Memory Limit | 128 MiB |
| Demo CPU Limit | 0.5 CPU |
| Workload Memory Limit | 64 MiB |
| Workload CPU Limit | 0.25 CPU |
| Default Request Count | 60 |
| Default Inter-request Interval | 0.25 seconds |

### Current Limitations

- Demo orders contain static synthetic data.
- Dependency failures are simulated at the HTTP layer.
- Fault state is ephemeral and intended for a single-worker process.
- The workload generator uses sequential requests rather than fixed-rate concurrent traffic.
- Centralized collection currently covers the demo API only.

## Prometheus Observability

OpsPilotAI integrates Prometheus for time-series metric collection, operational anomaly investigation, and recovery verification.

### Application Metrics

| Metric | Type | Purpose |
| --- | --- | --- |
| `opspilot_demo_http_requests_total` | Counter | HTTP request volume and error rates |
| `opspilot_demo_http_request_duration_seconds` | Histogram | Request latency and percentile estimation |

Metrics use normalized route templates to prevent excessive label cardinality. Health checks, documentation requests, fault-control requests, and metrics scrapes are excluded from order-processing statistics.

### Prometheus Infrastructure

| Property | Configuration |
| --- | --- |
| Version | Prometheus 3.13.5 LTS |
| Image | Multi-architecture digest-pinned image |
| Host Endpoint | http://127.0.0.1:9090 |
| Scrape Interval | 5 seconds |
| Scrape Timeout | 3 seconds |
| Data Retention | 7 days |
| Storage Retention Size | 512 MiB |
| Memory Limit | 512 MiB |
| CPU Limit | 0.5 CPU |
| Storage | Persistent Docker volume |
| Network | Sandbox |

Prometheus runs as a non-root process with a read-only root filesystem, restricted Linux capabilities, and disabled administrative and HTTP lifecycle APIs.

### Example PromQL Queries

Run these queries in the Prometheus UI while generating workload traffic. The examples use a one-minute observation window.

HTTP 5xx error percentage:

```promql
100 *
(
  sum(rate(opspilot_demo_http_requests_total{job="demo-api",status=~"5.."}[1m]))
  or
  0 * sum(rate(opspilot_demo_http_requests_total{job="demo-api"}[1m]))
)
/
sum(rate(opspilot_demo_http_requests_total{job="demo-api"}[1m]))
```

P95 latency (seconds):

```promql
histogram_quantile(
  0.95,
  sum by (le) (
    rate(opspilot_demo_http_request_duration_seconds_bucket{job="demo-api"}[1m])
  )
)
```

Request throughput (requests per second):

```promql
sum(rate(opspilot_demo_http_requests_total{job="demo-api"}[1m]))
```

Target availability:

```promql
up{job="demo-api"}
```

Rate and percentile queries require sufficient scrape samples and traffic. An empty result or undefined ratio is not evidence of healthy operation.

### Verified Operational Measurements

The following measurements were collected during the successful local Prometheus integration test on December 1, 2026, using 20-second observation windows. They are sandbox measurements, not production performance benchmarks.

| Scenario | HTTP 5xx Rate | P95 Latency | Throughput |
| --- | ---: | ---: | ---: |
| Normal | 0.00% | 4.7 ms | 4.80 req/s |
| Elevated Error Rate | 49.32% | 4.7 ms | 4.87 req/s |
| High Latency | 0.00% | 1,475 ms | 0.80 req/s |
| Dependency Failure | 100.00% | 4.7 ms | 4.80 req/s |
| Recovery | 0.00% | 4.7 ms | 4.80 req/s |

Historical metrics persist across Prometheus container recreation, and automated metric collection resumes following startup.

### Current Limitations

- Histogram-derived latency percentiles are estimates.
- The workload generator executes sequential requests.
- Prometheus is unauthenticated within the trusted local sandbox.
- Storage retention size is not a strict filesystem quota.
- Automated incident detection and agent-based evidence collection are implemented. Recovery scheduling is not yet integrated into the operational runtime.

## API Endpoints

### Control Plane Endpoints

| Method | Endpoint | Description |
| ------ | --------------- | ----------------------------------- |
| GET | `/health` | Independent application liveness |
| GET | `/ready` | Infrastructure dependency readiness |
| GET | `/docs` | Interactive Swagger documentation |
| GET | `/openapi.json` | OpenAPI specification |
| GET | `/incidents` | List persisted incidents |
| GET | `/incidents/{incident_id}` | Retrieve an incident |
| POST | `/incidents/{incident_id}/investigations` | Run an AI investigation |
| GET | `/investigations/{investigation_id}` | Retrieve an investigation |
| POST | `/investigations/{investigation_id}/remediation-attempts` | Generate a remediation proposal |
| GET | `/remediation-attempts/{attempt_id}` | Retrieve a remediation attempt |
| GET | `/remediation-attempts/{attempt_id}/review` | Retrieve review data and authorization fingerprint |
| POST | `/remediation-attempts/{attempt_id}/approval` | Record a human approval decision |

Incident, investigation, remediation and approval endpoints require
operator Bearer authentication. Execution and recovery reconciliation
APIs remain planned for Phase 7.

### Demo Application Endpoints

The demo API is available on host port 8002.

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/health` | Independent demo application liveness |
| GET | `/orders/{order_id}` | Retrieve a synthetic order |
| GET | `/metrics` | Prometheus metric exposition |
| POST | `/internal/faults` | Authenticated operational fault configuration |
| GET | `/internal/faults/state` | Retrieve the current fault identity and generation |
| POST | `/internal/faults/reset` | Conditionally reset the expected fault generation |

The internal fault-control endpoints require a valid `X-Demo-Fault-Token` header and are disabled when no token is configured. Supported sample order IDs are `1001` and `1002`.

### Example Control Plane Health Response

```json
{
  "status": "healthy",
  "service": "opspilot-api"
}
```

### Example Control Plane Readiness Response

With PostgreSQL and Redis enabled and available:

```json
{
  "status": "ready",
  "service": "opspilot-api",
  "database": "available",
  "redis": "available"
}
```

When Redis is unavailable:

```json
{
  "status": "not_ready",
  "service": "opspilot-api",
  "database": "available",
  "redis": "unavailable"
}
```

### Control Plane Readiness Behaviour

| PostgreSQL | Redis | HTTP Status |
| -------------- | ----------- | ----------- |
| Available | Disabled | 200 |
| Available | Available | 200 |
| Available | Unavailable | 503 |
| Unavailable | Available | 503 |
| Unavailable | Unavailable | 503 |
| Not Configured | Disabled | 503 |

When Redis is disabled, the `redis` field is omitted from the readiness response.

HTTP responses generated through the application middleware include an `X-Request-ID` header for request correlation and operational tracing.

## Structured Logging

OpsPilotAI generates structured JSON application logs designed to support future automated incident investigation and operational evidence collection. The control plane retains its existing stdout logging, while the demo runtime configures the same formatter with service identity `demo-api` and optional rotating file output.

Example HTTP request log:

```json
{
  "timestamp": "2026-11-28T06:40:12.000000Z",
  "level": "INFO",
  "service": "opspilot-api",
  "logger": "opspilot.http",
  "message": "HTTP request completed",
  "event": "http_request_completed",
  "method": "GET",
  "path": "/health",
  "status_code": 200,
  "duration_ms": 1.25,
  "request_id": "15947067-cfab-4bf3-8ab6-e8575e563af1"
}
```

The logging system supports:

- Automatic request correlation.
- Request execution duration measurement.
- Dynamic severity classification.
- Application startup and shutdown events.
- Exception type identification.
- Credential pattern redaction.
- Structured metadata validation.
- Sensitive query parameter exclusion.

Log sanitization is implemented as a defence-in-depth mechanism and is not a substitute for avoiding sensitive data exposure at its source.

### Demo Runtime Logging

The demo runtime is launched using `app.demo.runtime:create_runtime_app` with Uvicorn factory mode. It reuses the request ID and HTTP logging middleware without changing control plane startup. Uvicorn access logging is disabled for the containerized demo to avoid redundant plain-text request logs.

| Property | Value |
| --- | --- |
| Service identity | `demo-api` |
| Log output | stdout and optional JSON Lines file |
| Collector-enabled file | `/var/log/opspilot/demo-api.jsonl` |
| Rotation threshold | 5 MiB |
| Rotated backups | 3 |
| Approximate total file storage | 20 MiB |
| Log directory owner | UID/GID 10001 |
| Log directory permissions | 0750 |

File rotation has been unit-tested. The storage estimate is not a strict quota, and synchronous local file writes can introduce latency or encounter storage failures.

## Loki and Grafana Alloy Log Aggregation

Loki stores and queries application logs, while Grafana Alloy automatically reads the demo API's shared JSON log file and forwards records to Loki. The pipeline preserves original UTC event timestamps and request IDs for future correlation with Prometheus evidence.

### Infrastructure Configuration

| Property | Value |
| --- | --- |
| Loki version | 3.6.20 |
| Alloy version | v1.22.0 |
| Images | Digest-pinned multi-architecture images |
| Loki deployment | Single binary |
| Loki host endpoint | http://127.0.0.1:3100 |
| Loki index and schema | TSDB / v13 |
| Loki storage | Filesystem, `loki_data` named volume |
| Loki retention | 168 hours (7 days) |
| Loki memory / CPU | 512 MiB / 0.5 CPU |
| Alloy memory / CPU | 256 MiB / 0.5 CPU |
| Alloy runtime user | 10001:10001 |
| Alloy HTTP binding | Container loopback only, port 12345 |
| Shared log volume | `demo_logs` (read/write by demo, read-only by Alloy) |
| Alloy read-position storage | `/tmp/alloy` (temporary filesystem) |
| Network | Sandbox |

The collector uses `loki.source.file`, `loki.process` and `loki.write`. JSON timestamps are parsed using RFC3339Nano and forwarded to `http://loki:3100/loki/api/v1/push`. The application does not directly call Loki. Service and environment identify the log stream; high-cardinality request IDs and durations remain JSON fields, not configured index labels.

### Example LogQL Queries

After generating workload traffic, query all demo logs:

```logql
{service="demo-api",environment="sandbox"}
```

Retrieve order-processing errors:

```logql
{service="demo-api",environment="sandbox"} | json | path="/orders/{order_id}" | __error__="" | level="ERROR"
```

Retrieve HTTP 503 responses in the simulated dependency-failure scenario:

```logql
{service="demo-api",environment="sandbox"} | json | path="/orders/{order_id}" | __error__="" | status_code=503
```

Retrieve high-latency requests:

```logql
{service="demo-api",environment="sandbox"} | json | path="/orders/{order_id}" | __error__="" | duration_ms>=900
```

Retrieve a request by its correlation ID (replace the example ID with an actual response header):

```logql
{service="demo-api",environment="sandbox"} | json | __error__="" | request_id="c60d4764-e053-42e2-8b45-da5cf8338298"
```

Use Loki's HTTP API directly, or run these LogQL expressions in Grafana Explore with the Loki data source:

```bash
curl -fsS -G http://127.0.0.1:3100/loki/api/v1/query_range \
  --data-urlencode 'query={service="demo-api",environment="sandbox"} | json | level="ERROR"' \
  --data-urlencode 'since=15m' \
  --data-urlencode 'limit=100'
```

Query a time range containing the workload. Missing logs are not proof of healthy operation.

### Verified Application-to-Loki Evidence

The local integration test generated real HTTP requests and automatically retrieved all nine corresponding order logs through Alloy and Loki.

| Scenario | HTTP statuses | Retrieved logs |
| --- | --- | ---: |
| Normal | 200, 200 | 2 |
| Elevated error rate | 200, 500 | 2 |
| High latency | 200 | 1 |
| Simulated dependency failure | 503, 503 | 2 |
| Recovery | 200, 200 | 2 |
| Total | 6 successful, 3 errors | 9 |

All nine original timestamps and request IDs were verified against the application records and HTTP response headers. LogQL retrieved three error records, two HTTP 503 records and one high-latency record with an observed duration of 1,003.23 ms.

Example actual high-latency record retrieved on December 1, 2026:

```json
{
  "timestamp": "2026-12-01T07:39:38.390764Z",
  "level": "INFO",
  "service": "demo-api",
  "logger": "opspilot.http",
  "message": "HTTP request completed",
  "event": "http_request_completed",
  "method": "GET",
  "path": "/orders/{order_id}",
  "status_code": 200,
  "duration_ms": 1003.23,
  "request_id": "c60d4764-e053-42e2-8b45-da5cf8338298"
}
```

The simulated dependency failures are identifiable through the HTTP 503 records; a 503 alone does not establish a root cause in a real system. The high-latency record shows why successful HTTP status codes alone are insufficient for incident detection.

### Current Limitations

- Centralized log collection covers the demo API, not the control plane.
- Alloy read offsets are ephemeral; restarts can cause replay or duplicate delivery.
- File rotation is tested locally, but end-to-end delivery during rotation and prolonged Loki outages is not verified.
- Loki is unauthenticated within the trusted local sandbox and does not have a read-only root filesystem configured.
- Retention is asynchronous and does not impose a strict disk quota.
- The integration test uses temporary volumes; Loki persistence across container recreation has not been independently verified.
- This is not a lossless production logging pipeline. Programmatic Loki evidence retrieval is implemented.

## Grafana Operational Dashboard

Grafana OSS 13.3.2 combines Prometheus metrics and Loki logs in a single, version-controlled operational dashboard. It provides operator visualization and evidence exploration, not an automated incident detector.

### Infrastructure Configuration

| Property | Value |
| --- | --- |
| Image | `grafana/grafana:13.3.2-ubuntu` (multi-architecture digest-pinned) |
| Host endpoint | http://127.0.0.1:3000 |
| Runtime user | 472:472 |
| Memory / CPU | 512 MiB / 0.5 CPU |
| Persistent storage | `grafana_data` at `/var/lib/grafana` |
| Network | Sandbox |
| Admin username | `admin` |
| Admin password | `OPSPILOT_GRAFANA_ADMIN_PASSWORD` (required) |
| Anonymous access | Disabled |
| Public registration | Disabled |
| Dashboard and provisioning files | Read-only mounts |
| Dashboard UID | `opspilot-operational-overview` |
| Dashboard folder | OpsPilotAI |
| Dashboard time zone | UTC |
| Default time range / refresh | Last 15 minutes / 5 seconds |

### Automatically Provisioned Data Sources

| Name | UID | Internal URL | Default |
| --- | --- | --- | --- |
| Prometheus | `opspilot-prometheus` | `http://prometheus:9090` | Yes |
| Loki | `opspilot-loki` | `http://loki:3100` | No |

Both data sources are provisioned with fixed UIDs and proxy access. The dashboard is provisioned from `infrastructure/grafana/dashboards/operational-overview.json`, with UI editing disabled. Data source and dashboard configuration are maintained in Git.

### Operational Overview Panels

| Panel | Visualization | Evidence |
| --- | --- | --- |
| Demo API Availability | Stat | Prometheus scrape target status |
| Request Throughput | Stat | Requests per second over a one-minute rate window |
| HTTP 5xx Error Rate | Time series | Percentage of failed order requests |
| P95 Request Latency | Time series | Estimated 95th percentile latency in seconds |
| Application Logs | Logs | Structured order request records from Loki |

The metric panels use the PromQL expressions documented above. The log panel uses the demo service and sandbox labels and filters for the normalized order route. An absent error series is handled when traffic exists; an undefined ratio with no traffic is not equivalent to zero errors. Scrape availability does not prove that order processing is healthy.

### Verified Dashboard Behaviour

The dashboard was manually verified in a browser on December 1, 2026, using five consecutive 90-second workload phases.

| Scenario | Observed behaviour |
| --- | --- |
| Normal | Low latency and near-zero HTTP errors |
| Elevated error rate | Approximately 50% HTTP errors |
| High latency | P95 latency rose to approximately 1.5 seconds |
| Simulated dependency failure | HTTP 5xx rate approached 100% |
| Recovery | Error rate and latency returned toward baseline; 434 successful requests in the final phase |

At capture, the dashboard showed the demo scrape target as UP and throughput of approximately 4.33 requests per second. All five panels rendered, including structured application logs. These are observations from the local sandbox, not production performance guarantees. The one-minute rate windows smooth transitions between modes.

Automated testing also verified authentication, both provisioned data sources, all five panel definitions, retrieval of actual HTTP 503 metric and correlated log evidence through Grafana, and restoration of HTTP 200 responses. The browser rendering check was manual, not part of automated UI testing.

### Current Limitations

- Grafana is intended for authenticated local HTTP access, not public deployment.
- The initial admin password is supplied through the environment; existing Grafana storage retains its own credentials.
- The dashboard uses the sandbox's demo application metrics and logs only.
- Grafana API proxy endpoints are used for integration testing; the backend also implements programmatic evidence retrieval.
- Dashboard persistence across Grafana container recreation has not been independently tested.

## Complete Infrastructure Integration

The final Phase 2 integration test combines the eight long-running services in one uniquely named Docker Compose project.

| Service | Network | Host endpoint |
| --- | --- | --- |
| Control plane API | control | `127.0.0.1:8001` |
| PostgreSQL | control | `127.0.0.1:5433` |
| Redis | control | Not published |
| Demo API | sandbox | `127.0.0.1:8002` |
| Prometheus | sandbox | `127.0.0.1:9090` |
| Loki | sandbox | `127.0.0.1:3100` |
| Alloy | sandbox | Not published |
| Grafana | sandbox | `127.0.0.1:3000` |

Alembic runs as a separate one-shot migration service. The workload generator is optional and is not counted among the eight long-running services.

The expanded Grafana integration test verified:

- PostgreSQL and Redis startup using temporary credentials.
- Containerized Alembic migrations and the expected head revision.
- Simultaneous startup of the control plane and all sandbox services.
- Separate Docker network memberships for the two groups.
- Control plane health and PostgreSQL/Redis readiness before, during and after an injected HTTP 503 failure.
- Authenticated Grafana access and provisioned dashboard/data sources.
- Real Prometheus and Loki evidence retrieved through Grafana.
- Demo application recovery and removal of temporary containers, networks and volumes.

The expanded standalone test passed in 50.42 seconds locally. The final consolidated suite also passed. This verifies coexistence, network membership separation and the tested failure scenario; it does not demonstrate exhaustive fault isolation, automated investigation or remediation.

## Testing and Code Quality

OpsPilotAI follows an incremental test-driven development approach:

```text
RED → GREEN → REFACTOR → VERIFY
```

### Run Regular Backend Tests

From the project root:

```bash
cd backend
python -m pytest -v
```

The regular test suite does not require Docker.

### Run Tests with Coverage Enforcement

From the backend directory:

```bash
python -m pytest \
  --cov=app \
  --cov-report=term-missing \
  --cov-fail-under=100 \
  -v
```

### Demo Integration Tests

From the backend directory:

```bash
OPSPILOT_RUN_DEMO_INTEGRATION=1 \
python -m pytest tests/test_demo_integration.py -v
```

The demo integration suite verifies normal workload execution, controlled failures, latency simulation, application recovery, and workload credential isolation.

### Verify Linting and Formatting

From the project root:

```bash
python -m ruff check --config backend/pyproject.toml backend/ scripts/

python -m ruff format --config backend/pyproject.toml --check backend/ scripts/
```

### PostgreSQL Integration Tests

From the backend directory:

```bash
OPSPILOT_RUN_POSTGRES_INTEGRATION=1 \
python -m pytest tests/test_postgres_integration.py -v
```

The PostgreSQL integration suite verifies:

- Real database authentication.
- Connection pool reuse.
- Transaction persistence and rollback.
- Database outage detection and recovery.
- Containerized API connectivity.
- Migration schema permission isolation.
- Incident ORM persistence and database constraints.
- Migration upgrade, downgrade, and re-upgrade.
- Containerized migration execution.
- Migration credential isolation.
- Durable reset intent and acknowledgement persistence.
- Recovery attempt reservation and concurrent ownership.
- Retry scheduling and expired lease reconciliation.
- Atomic recovery settlement and transaction rollback.
- Lost commit acknowledgement handling.
- Recovery history preservation during migration operations.

The recovery attempt migration lifecycle test is also verified
independently against an empty database:

```bash
OPSPILOT_RUN_POSTGRES_INTEGRATION=1 \
python -m pytest tests/test_postgres_integration.py::test_recovery_attempt_migration_lifecycle -v
```

### Redis Integration Tests

From the backend directory:

```bash
OPSPILOT_RUN_REDIS_INTEGRATION=1 \
python -m pytest tests/test_redis_integration.py -v
```

The Redis integration suite verifies security restrictions, authenticated operations, combined-service connectivity, and outage recovery.

### Prometheus Integration Tests

From the backend directory:

```bash
OPSPILOT_RUN_PROMETHEUS_INTEGRATION=1 \
python -m pytest tests/test_prometheus_integration.py -v -s
```

The Prometheus integration suite verifies:

- Prometheus configuration validation and container readiness.
- Automated metric scraping and normal operational baseline.
- Elevated HTTP 5xx error-rate and P95 latency measurements.
- Request throughput and simulated dependency failure measurements.
- Operational recovery.
- Live approved execution through the execution service.
- PostgreSQL reset intent and acknowledgement persistence.
- Independent verification and atomic claim-based recovery settlement.
- Duplicate completion rejection and reset replay prevention.
- Historical metric persistence across container recreation.
- Resumed metric collection following container recreation.
- Temporary infrastructure cleanup.

The test uses actual HTTP requests and PromQL queries against an isolated Docker deployment. It includes timed observation windows, real PostgreSQL persistence and claim-based recovery settlement. The Phase 6 local run passed in 262.97 seconds.

### Loki and Alloy Integration Tests

From the backend directory:

```bash
OPSPILOT_RUN_LOKI_INTEGRATION=1 \
python -m pytest tests/test_loki_integration.py -v -s
```

The suite verifies Loki readiness, configuration validation, Alloy runtime restrictions, real application log collection, original timestamp preservation, request ID correlation, error and latency filtering, fault-token exclusion, and temporary resource cleanup. The initial standalone local run passed in 44.03 seconds, including the Alloy image pull.

### Grafana and Full Infrastructure Integration Tests

From the backend directory:

```bash
OPSPILOT_RUN_GRAFANA_INTEGRATION=1 \
python -m pytest tests/test_grafana_integration.py -v -s --tb=short
```

The test verifies simultaneous operation of all eight long-running services, migration execution, separate network memberships, control plane readiness during sandbox failure, dashboard provisioning, evidence retrieval through both Grafana data source proxies and recovery. Credentials and storage are temporary and isolated from persistent deployments.

### Complete Backend Test Suite

From the backend directory:

```bash
OPSPILOT_RUN_POSTGRES_INTEGRATION=1 \
OPSPILOT_RUN_REDIS_INTEGRATION=1 \
OPSPILOT_RUN_DEMO_INTEGRATION=1 \
OPSPILOT_RUN_PROMETHEUS_INTEGRATION=1 \
OPSPILOT_RUN_LOKI_INTEGRATION=1 \
OPSPILOT_RUN_GRAFANA_INTEGRATION=1 \
python -m pytest \
  --cov=app \
  --cov-report=term-missing \
  --cov-fail-under=100 \
  -v
```

Integration tests require Docker and available local ports 5433, 8001, 8002, 9090, 3100 and 3000.

They create isolated Docker Compose projects with temporary credentials and storage, which are removed after testing.

Permanent database, Redis, Grafana or fault-control credentials are not required.

### Automated Container Smoke Testing

Ensure port 8001 is available.

From the project root:

```bash
python scripts/container_smoke_test.py
```

The smoke test verifies:

- Docker Compose configuration.
- Docker image build and container startup.
- Application health.
- Non-root execution and restricted Linux capabilities.
- Container log rotation.
- Production environment configuration.
- Python dependency consistency.
- HTTP responses and request correlation.
- Structured logging.
- Sensitive query parameter exclusion.
- Graceful shutdown.
- Container and network cleanup.

### Automated PostgreSQL Smoke Testing

Ensure ports 8001 and 5433 are available.

From the project root:

```bash
python scripts/database_smoke_test.py
```

The smoke test verifies:

- Docker Compose database configuration.
- Mandatory password injection.
- PostgreSQL startup and health.
- SCRAM-SHA-256 authentication.
- Incorrect password rejection.
- Database read and write operations.
- Persistence across container recreation.
- CPU and memory limits.
- Restricted database role permissions.
- Application CRUD and sequence permissions.
- Unauthorized SQL operation rejection.
- Docker network membership.
- API-to-database DNS and TCP connectivity.
- Inter-container database authentication.
- Privileged credential isolation.
- Temporary container, network, and volume cleanup.

Each execution generates independent temporary credentials and creates a uniquely named Docker Compose project.

### Phase 6 Verification Results

Verified locally on December 6, 2026.

| Verification | Result |
| --- | --- |
| Regular Backend Tests | 2,128 passed |
| Tests Skipped During Regular Run | 47 |
| Regular Suite Failures | 0 |
| Application Statement Coverage | 100% |
| Covered Application Statements | 3,588/3,588 |
| PostgreSQL Integration Tests | 40 passed |
| Live Prometheus and PostgreSQL Recovery Test | 1 passed |
| Live Recovery Test Duration | 262.97 seconds |
| Ruff Linting and Formatting | Passed |
| Python Files Verified by Ruff | 190 |

The regular suite, PostgreSQL suite and live recovery test
were verified in separate runs.

#### Live Recovery Measurements

| Measurement | Observed Result |
| --- | --- |
| Pre-reset Error Rate | 100% |
| Post-reset Error Rate | 0% |
| Health Endpoint | Healthy |
| Availability | 100% |
| Request Throughput | 4.818 requests/second |
| P95 Latency | 4.7 milliseconds |
| Recovery Metric Samples | 12 |

The live integration test verified approved execution, durable
reset intent, acknowledgement persistence, independent recovery
verification, claim-based settlement, duplicate completion
rejection and reset replay prevention.

Investigation and approval records were seeded for the test.
The execution service, PostgreSQL database, Prometheus queries
and demo service requests were real.

These measurements describe the controlled local sandbox,
not production performance guarantees.

### Recovery Policy

| Parameter | Value |
| --- | --- |
| Minimum recovery observation period | 75 seconds |
| Maximum recovery attempts | 5 |
| Maximum recovery duration | 300 seconds |
| Recovery attempt lease | Up to 60 seconds |
| Retry cooldown | 30 seconds |
| Maximum recovery evidence age | 15 seconds |
| Minimum recovery metric samples | 8 |
| Minimum request throughput | 0.2 requests/second |
| Required availability | 100% |
| Maximum error rate | Strictly below 10% |
| Maximum p95 latency | Strictly below 500 milliseconds |

Recovery attempts verify existing reset outcomes; they do not replay
the state-changing reset operation. Acknowledgement persistence is
required before claim-based recovery becomes eligible.

### Historical Phase 2 Verification Results

| Verification | Result |
| --- | --- |
| Regular Backend Tests | 190 passing |
| PostgreSQL Integration Tests | 7 passing |
| Redis Integration Tests | 2 passing |
| Demo Integration Tests | 1 passing |
| Prometheus Integration Tests | 1 passing |
| Loki and Alloy Integration Tests | 1 passing |
| Grafana and Full Infrastructure Integration Tests | 1 passing |
| Total Docker Integration Tests | 13 passing |
| Total Backend Tests | 203 passing in a single run |
| Complete Suite Duration | 262.96 seconds |
| Application Statement Coverage | 100% |
| Covered Application Statements | 550/550 |
| Container Smoke Checks | 12 passing |
| PostgreSQL Smoke Checks | 24 passing |
| Total Infrastructure Smoke Checks | 36 passing |
| Ruff Linting | Passing |
| Ruff Formatting | Passing |
| Python Files Verified by Ruff | 70 |
| Linux ARM64 Container Compatibility | Verified |
| Linux AMD64 Foundation and Database Compatibility | Verified |
| Linux AMD64 Redis Integration | Verified |
| Linux AMD64 Demo Integration | Verified (CI run #9) |
| Linux AMD64 Prometheus Integration | CI run #10 passed (previous milestone) |
| Linux AMD64 Loki and Alloy Integration | CI run #11 passed (previous milestone) |
| Linux AMD64 Grafana and Full Infrastructure Integration | Pending at the Phase 2 checkpoint |
| CI Failure Detection | Verified |
| PostgreSQL Role Separation | Verified |
| Migration History Protection | Verified |
| Database Migration Lifecycle | Verified |
| Redis Authentication and ACLs | Verified |
| PostgreSQL Outage Recovery | Verified |
| Redis Outage Recovery | Verified |
| Controlled Incident Simulation | Verified |
| Automated Workload Generation | Verified |
| Workload Credential Isolation | Verified |
| Prometheus Metric Collection | Verified |
| PromQL Incident Measurements | Verified |
| Operational Recovery Verification | Verified |
| Historical Metric Persistence | Verified |
| Service-specific JSON Logging and Request Correlation | Verified |
| Rotating File Output | Verified in unit tests |
| Alloy Non-root and Read-only Mount Configuration | Verified |
| Application-to-Loki Log Collection | Verified |
| Original Log Timestamp Preservation | Verified |
| LogQL Incident Evidence Retrieval | Verified |
| Grafana Data Source and Dashboard Provisioning | Verified (2 data sources, 5 panels) |
| Grafana Browser Visualization | Manually verified |
| Grafana Anonymous Access Rejection | Verified |
| Full Infrastructure Operation | Verified (8 long-running services) |
| Control Plane and Sandbox Network Membership Separation | Verified |
| Control Plane Readiness During Simulated Sandbox Failure | Verified |
| Dependency Consistency (`pip check`) | Passed |
| Temporary Infrastructure Cleanup | Verified |

On December 1, 2026, the complete local backend suite passed with all six integration flags enabled: 203 passed in 262.96 seconds, no failures or skips, and 550/550 covered application statements. The regular suite separately passed 190 tests with 13 opt-in integration tests skipped. Prometheus CI run #10 and Loki/Alloy CI run #11 passed at earlier milestones. At that milestone, final Grafana and full infrastructure AMD64 CI verification was pending. Smoke-check totals reflect earlier verified runs.

The coverage gate measures application statements under `backend/app`. It does not imply complete branch coverage or coverage of all infrastructure and migration scripts.

## Dependency Management

OpsPilotAI uses Python 3.12.16 with explicitly pinned direct and transitive dependencies.

- `backend/requirements.txt`: Production dependencies.
- `backend/requirements-dev.txt`: Production and development dependencies.
- Docker uses digest-pinned base and infrastructure images.

Dependency updates should be deliberate and verified through the backend test suite, integration tests, Docker smoke tests, and GitHub Actions CI.

## Continuous Integration

GitHub Actions automatically verifies pushes to `main` and pull requests targeting `main`.

The workflow consists of two independent jobs.

### Backend Quality and Tests

- Python environment setup.
- Dependency installation and consistency verification.
- Ruff linting.
- Ruff formatting.
- Regular backend tests.
- 100% application statement coverage enforcement.

### Docker Build and Smoke Tests

- Docker environment verification.
- Docker Compose configuration validation.
- Linux AMD64 image build.
- Automated container smoke testing.
- Container architecture verification.
- PostgreSQL initialization script verification.
- PostgreSQL infrastructure smoke testing.
- PostgreSQL integration testing.
- Database migration lifecycle verification.
- Docker migration execution verification.
- Redis integration testing.
- Redis security and outage recovery verification.
- Demo application and automated workload integration testing.
- Controlled operational failure and workload credential isolation verification.
- Prometheus integration testing and operational metric verification (CI run #10 passed).
- Loki and Alloy integration testing (CI run #11 passed).
- Grafana and full infrastructure integration testing (`OPSPILOT_RUN_GRAFANA_INTEGRATION=1`). See GitHub Actions for the latest remote verification status.

PostgreSQL, Redis, demo, Prometheus, Loki and Grafana integration suites must run sequentially to avoid conflicts over shared host ports.

The CI pipeline has also been tested against an intentionally failing test on a temporary branch to verify regression detection.

## Security and Operational Limitations

OpsPilotAI is currently a development and controlled infrastructure sandbox rather than a production-ready autonomous remediation system.

Current limitations include:

- Database readiness verifies authenticated connectivity rather than migration revision compatibility.
- Migration execution must be serialized by the operator.
- Concurrent migration locking has not yet been implemented.
- Older PostgreSQL volumes may require manual migration schema provisioning.
- Database downgrades may permanently delete application data.
- Migration 0009 rejects downgrades that would discard persisted
  recovery attempt records.
- Redis is intentionally ephemeral and is not a durable job store.
- Redis coordination primitives do not yet constitute a complete distributed locking system.
- Redis authentication traffic is not encrypted within the local Docker network.
- Docker administrators can access environment-based credentials.
- Production secret management and high availability remain outside the current implementation.
- Demo operational failures are controlled simulations rather than real external infrastructure outages.
- Demo fault state and metrics are process-local and assume single-worker execution.
- The automated workload generator uses sequential requests rather than fixed-rate concurrent traffic.
- Prometheus latency percentiles are histogram-based estimates.
- Prometheus is unauthenticated within the trusted local sandbox.
- Prometheus storage retention limits do not constitute strict filesystem quotas.
- Centralized log aggregation is implemented for the demo API only.
- Alloy read positions are ephemeral, and log replay is possible after restart.
- End-to-end delivery during file rotation or prolonged Loki outages has not been verified.
- Loki is unauthenticated in the trusted sandbox; retention is not a strict disk quota.
- Grafana uses local HTTP and environment-based initial administrator credentials; public deployment and production authentication are not configured.
- Separate Docker network memberships have been verified, but comprehensive network penetration testing has not been performed.
- Remediation execution is restricted to the controlled demo sandbox.
- Automatic recovery scheduling is not yet integrated into the runtime.
- Interrupted resets without durable acknowledgement require manual review.
- Recovery ownership is enforced by application repositories,
  PostgreSQL row locking and database constraints. Direct SQL writes
  that bypass repository validation are outside the application-level
  ownership protection boundary.
- Live execution integration uses seeded investigation and approval data.
- Operator-facing execution and recovery endpoints remain planned.
- Production deployment and autonomous infrastructure remediation
  are outside the verified scope.

The implemented remediation workflows enforce restricted execution permissions, explicit human approval for state-changing actions, operational evidence and auditable actions.

## Development Roadmap

| Phase | Description | Status |
| --- | --- | --- |
| Phase 1 | Backend foundation, logging, Docker and CI | Complete |
| Phase 2 | DevOps infrastructure and observability | Complete locally |
| Phase 3 | Incident detection and evidence collection | Complete locally |
| Phase 4 | Agentic investigation and root cause analysis | Complete locally |
| Phase 5 | Remediation planning and human approval | Complete locally |
| Phase 6 | Controlled execution and recovery verification | Complete locally |
| Phase 7 | Agent evaluation and operator-facing API integration | Next |
| Phase 8 | Dashboard, deployment and portfolio presentation | Planned |

Phase 6 includes real PostgreSQL transaction and concurrency
verification, interrupted recovery reconciliation and a live
Prometheus-backed recovery integration test.

## Project Status

OpsPilotAI has completed the local implementation and verification
of its first six development phases.

The backend supports incident detection, agentic investigation,
policy-controlled remediation planning, human approval, controlled
sandbox execution and durable recovery verification.

The latest regular backend suite passed 2,128 tests with 100%
application statement coverage. All 40 PostgreSQL integration
tests and the live recovery integration test passed separately.

The next milestone is Phase 7: operator-facing API integration,
agent evaluation and benchmarking.

The project remains under active development. Production readiness
and the latest remote CI results must be evaluated separately.
