# OpsPilotAI

[![OpsPilotAI CI](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12.16-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165.0-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16.16-4169E1)
![Redis](https://img.shields.io/badge/Redis-8.2.11-DC382D)
![Prometheus](https://img.shields.io/badge/Prometheus-3.13.5-E6522C)
![Loki](https://img.shields.io/badge/Loki-3.6.20-F46800)
![Alloy](https://img.shields.io/badge/Alloy-1.22.0-F46800)
![Docker](https://img.shields.io/badge/Docker-Enabled-2496ED)
![Tests](https://img.shields.io/badge/Tests-202-brightgreen)
![Coverage](https://img.shields.io/badge/Statement%20Coverage-100%25-brightgreen)
![Status](https://img.shields.io/badge/Status-In%20Development-orange)

## Overview

OpsPilotAI is an agentic DevOps incident investigation and remediation system designed to detect operational incidents, collect infrastructure evidence, identify potential root causes, propose remediation strategies, and verify system recovery.

The project aims to combine large language models, agentic workflows, infrastructure observability, and controlled automation to assist DevOps engineers in investigating and resolving operational failures.

The system is being developed with an emphasis on reliability, security, explainability, human oversight, and test-driven development.

The current implementation establishes the backend, persistence,
migration, coordination, container infrastructure, controlled
incident simulation, automated workload generation, and
Prometheus-based metrics and Loki-based log aggregation through Grafana Alloy,
required for subsequent agentic workflows.

The operational sandbox generates reproducible application failures
and collects measurable evidence through HTTP error rates, request
latency histograms, service availability, request throughput, and correlated
structured application logs.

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

### Infrastructure and Engineering

- Digest-pinned Docker images.
- Multi-stage Docker builds.
- Non-root container execution.
- Restricted Linux capabilities.
- Container CPU and memory limits.
- Docker Compose orchestration.
- Automated container health checks.
- Automated infrastructure smoke testing.
- Real PostgreSQL, Redis, demo workload, Prometheus, and Loki/Alloy integration tests.
- Pinned production and development dependencies.
- GitHub Actions continuous integration.
- Incremental test-driven development.
- Enforced 100% application statement coverage.

## Planned Agentic Capabilities

- Automated infrastructure incident detection.
- Extend centralized log collection to the control plane where needed.
- Automated metrics and log evidence retrieval.
- Time-correlated operational evidence analysis.
- Multi-step AI-powered incident investigation.
- Evidence-based root cause analysis.
- Automated remediation planning.
- Human approval before remediation execution.
- Controlled infrastructure remediation.
- Post-remediation recovery verification.
- Incident reports and investigation timelines.
- Agent performance evaluation and benchmarking.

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

### Planned Technologies

| Component | Technology |
| ---------------------------- | ----------------------------------------- |
| Agentic Workflow | LangGraph |
| LLM Integration | Groq / Provider-independent LLM interface |
| Infrastructure Visualization | Grafana |
| Frontend | React and Vite |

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

        WORKLOAD --> DEMO
        FAULTS --> DEMO
        DEMO --> METRICS
        PROM -->|Scrape every 5 seconds| METRICS
        PROM --> TSDB
        DEMO --> FILES
        FILES -->|Read-only file collection| ALLOY
        ALLOY -->|Push logs| LOKI
        LOKI --> LOGSTORE
    end

    CLIENT --> API
    OPERATOR[Local Operator] --> FAULTS
    OPERATOR --> PROM
    OPERATOR --> LOKI
```

PostgreSQL provides durable application persistence, while Redis provides temporary state and coordination primitives.

The FastAPI application and migration service use independent database credentials.

### Planned Incident Investigation Workflow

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

The incident investigation workflow represents the target architecture. AI-powered investigation, remediation, and recovery workflows will be implemented in subsequent development phases.

## Project Structure

Key files and directories:

```text
OpsPilotAI/
├── .github/
│   └── workflows/
│       └── ci.yml
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   │   ├── health.py
│   │   │   │   └── readiness.py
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
│   │   │   └── incident.py
│   │   ├── schemas/
│   │   │   └── health.py
│   │   └── main.py
│   ├── migrations/
│   │   ├── versions/
│   │   │   └── 0001_create_incidents.py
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
│   └── alloy/
│       └── config.alloy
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

The initial expected revision is `0001_create_incidents (head)`.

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

The demo application, Prometheus, Loki and Alloy can be started independently
of the PostgreSQL and Redis control plane. The combined observability
deployment below uses the same Compose overlays verified separately by
the integration suites; simultaneous full-stack verification is a later milestone.

Ensure ports 8002, 9090 and 3100 are available.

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
  up -d --build --wait demo-api prometheus loki alloy
```

Available endpoints:

- Demo API health: http://127.0.0.1:8002/health
- Sample order: http://127.0.0.1:8002/orders/1001
- Application metrics: http://127.0.0.1:8002/metrics
- Prometheus UI: http://127.0.0.1:9090
- Prometheus scrape targets: http://127.0.0.1:9090/targets
- Loki readiness: http://127.0.0.1:3100/ready
- Loki log query API: http://127.0.0.1:3100/loki/api/v1/query_range

Loki readiness is verified through its HTTP endpoint. A running container alone is not proof that log collection is ready. Alloy has no published host port.

```bash
curl -fsS http://127.0.0.1:3100/ready
```

If Loki is not yet ready, repeat the readiness check before querying. Allow time for Alloy to forward the generated logs.

### Generate Automated Workload

```bash
docker compose \
  --project-name opspilot-observability \
  -f compose.yaml \
  -f compose.demo.yaml \
  -f compose.prometheus.yaml \
  -f compose.loki.yaml \
  -f compose.alloy.yaml \
  --profile workload \
  run --rm -T --no-deps demo-workload \
  python -m app.demo --requests 100 --interval 0.25
```

The workload generator submits controlled requests to the demo application and produces a JSON summary containing request counts, HTTP response codes, and transport failures.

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
  down
```

The Prometheus time-series, Loki data and shared demo log volumes are retained.
Alloy read-position state is temporary and is not retained across container restarts.

Do not use `down --volumes` unless permanent deletion of historical
metrics and logs is explicitly intended.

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

The demo API and its observability services use the sandbox network. Alloy runs as UID/GID 10001 with a read-only root filesystem, a temporary writable filesystem and a read-only shared log mount. It does not receive the Docker socket or fault-control credentials. Loki is configured with a non-root user and restricted capabilities, but its root filesystem is not configured read-only.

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

The application role can read, insert, update, and delete application records but cannot perform administrative operations or modify the application schema.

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

The Incident ORM model is implemented and verified against PostgreSQL. Incident detection, public incident-management endpoints, and agentic investigation workflows remain planned.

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
- Automated incident detection and agent-based evidence collection remain planned.

## API Endpoints

### Control Plane Endpoints

| Method | Endpoint | Description |
| ------ | --------------- | ----------------------------------- |
| GET | `/health` | Independent application liveness |
| GET | `/ready` | Infrastructure dependency readiness |
| GET | `/docs` | Interactive Swagger documentation |
| GET | `/openapi.json` | OpenAPI specification |

### Demo Application Endpoints

The demo API is available on host port 8002.

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/health` | Independent demo application liveness |
| GET | `/orders/{order_id}` | Retrieve a synthetic order |
| GET | `/metrics` | Prometheus metric exposition |
| POST | `/internal/faults` | Authenticated operational fault configuration |

The fault configuration endpoint requires a valid `X-Demo-Fault-Token` header and is disabled when no token is configured. Supported sample order IDs are `1001` and `1002`.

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

Use Loki's HTTP API before Grafana dashboards are implemented:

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
- This is not a lossless production logging pipeline. Automated agent-based retrieval remains planned.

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
- Historical metric persistence across container recreation.
- Resumed metric collection following container recreation.
- Temporary infrastructure cleanup.

The test uses actual HTTP requests and PromQL queries against an isolated Docker deployment. It includes timed observation windows and takes approximately two and a half minutes in the verified local run.

### Loki and Alloy Integration Tests

From the backend directory:

```bash
OPSPILOT_RUN_LOKI_INTEGRATION=1 \
python -m pytest tests/test_loki_integration.py -v -s
```

The suite verifies Loki readiness, configuration validation, Alloy runtime restrictions, real application log collection, original timestamp preservation, request ID correlation, error and latency filtering, fault-token exclusion, and temporary resource cleanup. The initial standalone local run passed in 44.03 seconds, including the Alloy image pull.

### Complete Backend Test Suite

From the backend directory:

```bash
OPSPILOT_RUN_POSTGRES_INTEGRATION=1 \
OPSPILOT_RUN_REDIS_INTEGRATION=1 \
OPSPILOT_RUN_DEMO_INTEGRATION=1 \
OPSPILOT_RUN_PROMETHEUS_INTEGRATION=1 \
OPSPILOT_RUN_LOKI_INTEGRATION=1 \
python -m pytest \
  --cov=app \
  --cov-report=term-missing \
  --cov-fail-under=100 \
  -v
```

Integration tests require Docker and available local ports 5433, 8001, 8002, 9090, and 3100.

They create isolated Docker Compose projects with temporary credentials and storage, which are removed after testing.

Permanent database, Redis, or fault-control credentials are not required.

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

### Current Verification Results

| Verification | Result |
| --- | --- |
| Regular Backend Tests | 190 passing |
| PostgreSQL Integration Tests | 7 passing |
| Redis Integration Tests | 2 passing |
| Demo Integration Tests | 1 passing |
| Prometheus Integration Tests | 1 passing |
| Loki and Alloy Integration Tests | 1 passing |
| Total Backend Tests | 202 passing in a single run |
| Complete Suite Duration | 215.66 seconds |
| Application Statement Coverage | 100% |
| Covered Application Statements | 550/550 |
| Container Smoke Checks | 12 passing |
| PostgreSQL Smoke Checks | 24 passing |
| Total Infrastructure Smoke Checks | 36 passing |
| Ruff Linting | Passing |
| Ruff Formatting | Passing |
| Python Files Verified by Ruff | 69 |
| Linux ARM64 Container Compatibility | Verified |
| Linux AMD64 Foundation and Database Compatibility | Verified |
| Linux AMD64 Redis Integration | Verified |
| Linux AMD64 Demo Integration | Verified (CI run #9) |
| Linux AMD64 Prometheus Integration | CI run #10 passed (previous milestone) |
| Linux AMD64 Loki and Alloy Integration | CI verification pending |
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
| Temporary Infrastructure Cleanup | Verified |

On December 1, 2026, the complete local backend suite passed with all integration flags enabled: 202 passed in 215.66 seconds, no failures or skips, and 550/550 covered application statements. The regular suite separately passed 190 tests with 12 opt-in integration tests skipped. Prometheus CI run #10 passed at the previous milestone; the updated Loki/Alloy milestone awaits AMD64 CI verification. Smoke-check totals reflect earlier verified runs.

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
- Loki and Alloy integration testing is ready for CI; add the dedicated `OPSPILOT_RUN_LOKI_INTEGRATION=1` step after Prometheus if not already present. AMD64 verification remains pending.

PostgreSQL, Redis, demo, Prometheus and Loki integration suites must run sequentially to avoid conflicts over shared host ports.

The CI pipeline has also been tested against an intentionally failing test on a temporary branch to verify regression detection.

## Security and Operational Limitations

OpsPilotAI is currently a development and controlled infrastructure sandbox rather than a production-ready autonomous remediation system.

Current limitations include:

- Database readiness verifies authenticated connectivity rather than migration revision compatibility.
- Migration execution must be serialized by the operator.
- Concurrent migration locking has not yet been implemented.
- Older PostgreSQL volumes may require manual migration schema provisioning.
- Database downgrades may permanently delete application data.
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
- Agent-based evidence retrieval remains planned.
- Agentic investigation and remediation workflows have not yet been implemented.

Future remediation workflows will prioritize restricted execution permissions, explicit human approval, operational evidence, and auditable actions.

## Development Roadmap

| Phase | Description | Status |
| ------- | ------------------------------------------------ | ----------- |
| Phase 1 | Project foundation, logging, Docker and CI | Complete |
| Phase 2 | DevOps infrastructure sandbox | In Progress |
| Phase 3 | Incident detection and evidence collection | Planned |
| Phase 4 | Agentic investigation and root cause analysis | Planned |
| Phase 5 | Remediation planning and human approval | Planned |
| Phase 6 | Controlled execution and recovery verification | Planned |
| Phase 7 | Agent evaluation and benchmarking | Planned |
| Phase 8 | Dashboard, deployment and portfolio presentation | Planned |

### Phase 2 — Infrastructure Sandbox

- [x] Infrastructure architecture and security
- [x] PostgreSQL infrastructure
- [x] SQLAlchemy integration
- [x] Alembic database migrations
- [x] Redis infrastructure
- [x] Demo application
- [x] Controlled incident simulation and workload generation
- [x] Prometheus metrics collection
- [ ] Loki log aggregation with Alloy — locally verified; CI pending
- [ ] Grafana dashboards
- [ ] Complete infrastructure integration

## Project Status

OpsPilotAI is currently under active development.

The application foundation, structured logging system, container infrastructure, PostgreSQL persistence, SQLAlchemy ORM, Alembic migrations, and Redis connectivity have been implemented.

The persistent Incident model provides the initial domain foundation for subsequent incident detection, evidence collection, and investigation workflows.

The isolated operational sandbox provides authenticated fault simulation, reproducible application failures, automated workload generation, and controlled recovery verification.

Prometheus provides automated time-series metric collection, HTTP error-rate measurement, request latency analysis, throughput measurement, and persistent historical evidence. Normal operation, elevated error rates, high latency, simulated dependency failures, and recovery have been verified locally.

Loki and Grafana Alloy provide automatic collection of genuine demo application logs, with original timestamps, normalized paths, severity, request durations and correlation IDs. The complete local backend regression suite passed all 202 tests with 100% application statement coverage. Loki/Alloy AMD64 CI verification remains pending.

The next milestone introduces Grafana visualization and a focused operational dashboard, followed by complete infrastructure integration.

Subsequent development phases will focus on automated incident detection, evidence collection, LangGraph-powered investigation, root cause analysis, remediation planning, human approval, and controlled recovery verification.
