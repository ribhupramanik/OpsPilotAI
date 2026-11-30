# OpsPilotAI

[![OpsPilotAI CI](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12.16-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165.0-009688)
![Docker](https://img.shields.io/badge/Docker-Enabled-2496ED)
![Coverage](https://img.shields.io/badge/Statement%20Coverage-100%25-brightgreen)
![Status](https://img.shields.io/badge/Status-In%20Development-orange)

## Overview

OpsPilotAI is an agentic DevOps incident investigation and remediation system designed to detect operational incidents, collect infrastructure evidence, identify potential root causes, propose remediation strategies, and verify system recovery.

The project aims to combine large language models, agentic workflows, infrastructure observability, and controlled automation to assist DevOps engineers in investigating and resolving operational failures.

The system is being developed with an emphasis on reliability, security, explainability, human oversight, and test-driven development.

## Current Features

- Modular FastAPI backend architecture
- Centralized and validated application configuration
- Structured JSON application logging
- Request correlation using UUID-based identifiers
- Concurrent request context isolation
- HTTP request logging and execution duration tracking
- Structured exception handling and failure correlation
- Sensitive credential pattern redaction
- Application lifecycle logging
- Multi-stage Docker builds
- Non-root container execution
- Automated container health checks
- Docker Compose orchestration
- Automated container smoke testing
- Pinned production and development dependencies
- GitHub Actions continuous integration

## Planned Agentic Capabilities

- Automated infrastructure incident detection
- Operational metrics and log collection
- Multi-step AI-powered incident investigation
- Evidence-based root cause analysis
- Automated remediation planning
- Human approval before remediation execution
- Controlled infrastructure remediation
- Post-remediation recovery verification
- Incident reports and investigation timelines
- Agent performance evaluation and benchmarking

## Technology Stack

### Currently Implemented

| Component               | Technology        |
| ----------------------- | ----------------- |
| Programming Language    | Python 3.12.16    |
| Backend Framework       | FastAPI           |
| Database                | PostgreSQL 16.16  |
| ASGI Server             | Uvicorn           |
| Configuration           | Pydantic Settings |
| Validation              | Pydantic          |
| Testing                 | Pytest            |
| Test Coverage           | Pytest-cov        |
| Linting and Formatting  | Ruff              |
| Containerization        | Docker            |
| Container Orchestration | Docker Compose    |
| Continuous Integration  | GitHub Actions    |

### Planned Technologies

| Component                      | Technology                                |
| ------------------------------ | ----------------------------------------- |
| Agentic Workflow               | LangGraph                                 |
| LLM Integration                | Groq / Provider-independent LLM interface |
| Database                       | PostgreSQL                                |
| ORM                            | SQLAlchemy                                |
| Database Migrations            | Alembic                                   |
| Background Task Infrastructure | Redis                                     |
| Metrics Collection             | Prometheus                                |
| Log Aggregation                | Loki                                      |
| Infrastructure Visualization   | Grafana                                   |
| Frontend                       | React and Vite                            |

## Planned Incident Investigation Workflow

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

The above diagram represents the target architecture. Agentic investigation and remediation capabilities are planned for subsequent development phases.

## Project Structure

```text
OpsPilotAI/
├── .github/
│   └── workflows/
│       └── ci.yml
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   └── router.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── logging.py
│   │   │   ├── log_sanitization.py
│   │   │   └── request_context.py
│   │   ├── middleware/
│   │   │   ├── http_logging.py
│   │   │   └── request_id.py
│   │   ├── schemas/
│   │   └── main.py
│   ├── tests/
│   ├── .dockerignore
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── requirements-dev.txt
├── scripts/
│   └── container_smoke_test.py
├── .env.example
├── .gitignore
├── compose.yaml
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

```bash
cp .env.example .env
```

The application supports the following configuration variables:

| Variable               | Default     |
| ---------------------- | ----------- |
| `OPSPILOT_APP_NAME`    | OpsPilot AI |
| `OPSPILOT_APP_VERSION` | 0.1.0       |
| `OPSPILOT_ENVIRONMENT` | development |
| `OPSPILOT_DEBUG`       | false       |
| `OPSPILOT_LOG_LEVEL`   | INFO        |

### Start the Development Server

```bash
cd backend

python -m uvicorn app.main:app --reload --port 8000 --no-access-log
```

The application is available at:

- Health endpoint: http://127.0.0.1:8000/health
- Swagger documentation: http://127.0.0.1:8000/docs
- OpenAPI schema: http://127.0.0.1:8000/openapi.json

## Running with Docker

### Build and Start the Application

```bash
docker compose up -d --build --wait
```

The containerized API is available at:

- Health endpoint: http://127.0.0.1:8001/health
- Swagger documentation: http://127.0.0.1:8001/docs
- OpenAPI schema: http://127.0.0.1:8001/openapi.json

### Container Status and Logs

```bash
docker compose ps
docker compose logs -f api
```

### Stop the Application

```bash
docker compose down
```

### Container Security

The backend container uses:

- A digest-pinned Python base image
- Multi-stage Docker builds
- A dedicated non-root runtime user
- Restricted Linux capabilities
- Privilege escalation protection
- Localhost-only published ports
- Structured JSON application logging
- Credential pattern redaction
- Container log rotation
- HTTP-based health checks


## PostgreSQL Infrastructure

OpsPilotAI uses a dedicated PostgreSQL 16 database for control plane persistence.

The database infrastructure is configured separately from the base application through `compose.database.yaml`.

### Database Integration

OpsPilotAI uses SQLAlchemy 2.0 and Psycopg 3 for synchronous PostgreSQL connectivity.

The database integration provides:

- Application-scoped database engine and connection pool.
- Request-scoped database sessions through FastAPI dependency injection.
- Explicit transaction commits and automatic rollback on exceptions.
- Guaranteed session cleanup attempts and engine disposal during application shutdown.
- Environment-driven database activation.
- Restricted application-role authentication.
- Independent liveness and database readiness endpoints.
- Database outage detection and connection recovery without restarting the API.


### Database Migrations

OpsPilotAI uses Alembic 1.20.1 to manage version-controlled PostgreSQL database migrations.

The migration infrastructure provides:

- SQLAlchemy 2.0 declarative ORM models.
- Shared schema configuration and deterministic constraint naming.
- Independent application and migration credentials.
- Protected migration history in a dedicated PostgreSQL schema.
- Offline SQL generation without database credentials.
- Verified database upgrade, downgrade and re-upgrade operations.
- ORM-to-database schema comparison.
- Dedicated non-root Docker migration service.

#### Database Schema Separation

| Schema | Purpose |
|---|---|
| `opspilot` | Application data and ORM models |
| `opspilot_migrations` | Alembic migration version history |

The runtime application connects using `opspilot_app`, while database migrations execute using `opspilot_migrator`.

The runtime application cannot create, alter or drop database tables, or access the migration history schema.

#### Initial Incident Model

The initial migration, `0001_create_incidents`, creates the `opspilot.incidents` table.

The model supports UUID identifiers, incident titles, descriptions, affected services, severity levels, lifecycle status and timezone-aware creation timestamps.

Database constraints enforce supported severity levels and lifecycle statuses.

#### Migration Execution

Database migrations are executed explicitly through a dedicated one-shot Docker service rather than automatically during FastAPI startup.

The migration service uses the same backend image but receives independent migration credentials.

#### Current Limitations

Database readiness currently verifies authenticated connectivity rather than migration revision compatibility.

Migration execution must be serialized by the operator. Concurrent migration locking has not yet been implemented.

Existing PostgreSQL volumes created before the migration schema was introduced require one-time schema provisioning.

Downgrading a migration may permanently delete application data and must not be performed without appropriate review and backups.

#### Health and Readiness

| Endpoint | Purpose |
|---|---|
| `GET /health` | Application liveness |
| `GET /ready` | Authenticated database connectivity |

The readiness endpoint executes `SELECT 1` and returns HTTP 503 when PostgreSQL is unavailable or database connectivity has not been configured.

Database activation is disabled by default and can be enabled using `OPSPILOT_DATABASE_ENABLED=true`.

The database Docker Compose overlay automatically enables PostgreSQL connectivity using the restricted application role.

#### PostgreSQL Integration Tests

The integration suite verifies real database authentication, connection reuse, transaction persistence, rollback, outage detection and recovery, including communication between the containerized API and PostgreSQL.

Run the integration tests from the backend directory:

```bash
OPSPILOT_RUN_POSTGRES_INTEGRATION=1 \
python -m pytest tests/test_postgres_integration.py -v
```

Integration tests require Docker and available local ports 5433 and 8001. They create an isolated Docker Compose project with temporary credentials and storage, which are cleaned up after testing.

The regular backend test suite does not require Docker.

#### Current Verification

- 106 regular backend tests.
- 4 PostgreSQL integration tests.
- 100% application statement coverage.
- 12 container infrastructure smoke checks.
- 23 PostgreSQL infrastructure smoke checks.

### Database Integration

OpsPilotAI uses SQLAlchemy 2.0 and Psycopg 3 for synchronous PostgreSQL connectivity.

The database integration provides:

- Application-scoped database engine and connection pool.
- Request-scoped database sessions through FastAPI dependency injection.
- Explicit transaction commits and automatic rollback on exceptions.
- Guaranteed session cleanup attempts and engine disposal during application shutdown.
- Environment-driven database activation.
- Restricted application-role authentication.
- Independent liveness and database readiness endpoints.
- Database outage detection and connection recovery without restarting the API.

#### Health and Readiness

| Endpoint | Purpose |
|---|---|
| `GET /health` | Application liveness |
| `GET /ready` | Authenticated database connectivity |

The readiness endpoint executes `SELECT 1` and returns HTTP 503 when PostgreSQL is unavailable or database connectivity has not been configured.

Database activation is disabled by default and can be enabled using `OPSPILOT_DATABASE_ENABLED=true`.

The database Docker Compose overlay automatically enables PostgreSQL connectivity using the restricted application role.

#### PostgreSQL Integration Tests

The integration suite verifies real database authentication, connection reuse, transaction persistence, rollback, outage detection and recovery, including communication between the containerized API and PostgreSQL.

Run the integration tests from the backend directory:

```bash
OPSPILOT_RUN_POSTGRES_INTEGRATION=1 \
python -m pytest tests/test_postgres_integration.py -v
```

Integration tests require Docker and available local ports 5433 and 8001. They create an isolated Docker Compose project with temporary credentials and storage, which are cleaned up after testing.

The regular backend test suite does not require Docker.

#### Current Verification

- 106 regular backend tests.
- 4 PostgreSQL integration tests.
- 100% application statement coverage.
- 12 container infrastructure smoke checks.
- 23 PostgreSQL infrastructure smoke checks.

### Database Configuration

| Property | Value |
|---|---|
| Database | opspilot |
| Application schema | opspilot |
| Docker hostname | postgres |
| Internal port | 5432 |
| Local host port | 5433 |
| Host binding | 127.0.0.1 |
| Authentication | SCRAM-SHA-256 |
| Memory limit | 512 MiB |
| CPU limit | 1 CPU |
| Shared memory | 128 MiB |

### Database Roles

| Role | Responsibility |
|---|---|
| opspilot_admin | Database initialization and administration |
| opspilot_migrator | Application schema ownership and database migrations |
| opspilot_app | Restricted application data access |

The application role can read, insert, update and delete application records but cannot perform administrative operations or modify the application schema.

PostgreSQL initialization scripts establish role separation, schema ownership and default table and sequence privileges.

### Required Environment Variables

- `OPSPILOT_POSTGRES_PASSWORD`
- `OPSPILOT_POSTGRES_MIGRATOR_PASSWORD`
- `OPSPILOT_POSTGRES_APP_PASSWORD`

All three passwords must be non-empty and distinct.

Actual credentials must be stored outside version control.

### Automated PostgreSQL Smoke Testing

Ensure ports 8001 and 5433 are available before running the database smoke test.

```bash
python scripts/database_smoke_test.py
```

The smoke test automatically verifies:

- Docker Compose database configuration
- Mandatory password injection
- PostgreSQL startup and health
- SCRAM-SHA-256 authentication
- Incorrect password rejection
- Database read and write operations
- Persistence across container recreation
- CPU and memory limits
- Restricted database role permissions
- Application CRUD and sequence permissions
- Unauthorized SQL operation rejection
- Docker network membership
- API-to-database DNS and TCP connectivity
- Inter-container database authentication
- Privileged credential isolation
- Temporary container, network and volume cleanup

Each execution generates independent temporary credentials and creates a uniquely named Docker Compose project.

The database smoke test does not require permanent database credentials or an existing database volume.

Database initialization scripts are executed only when PostgreSQL initializes a fresh data directory.

SQLAlchemy application integration and Alembic database migrations are planned for the next development milestones.

## API Endpoints

| Method | Endpoint        | Description                       |
| ------ | --------------- | --------------------------------- |
| GET    | `/health`       | Application health status         |
| GET    | `/docs`         | Interactive Swagger documentation |
| GET    | `/openapi.json` | OpenAPI specification             |

### Example Health Response

```json
{
  "status": "healthy",
  "service": "opspilot-api"
}
```

HTTP responses generated through the application middleware include an `X-Request-ID` header for request correlation and operational tracing.

## Structured Logging

OpsPilotAI generates structured JSON application logs designed to support future automated incident investigation and operational evidence collection.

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

- Automatic request correlation
- Request execution duration measurement
- Dynamic severity classification
- Application startup and shutdown events
- Exception type identification
- Credential pattern redaction
- Structured metadata validation
- Sensitive query parameter exclusion

Log sanitization is implemented as a defence-in-depth mechanism and is not a substitute for avoiding sensitive data exposure at its source.

## Testing and Code Quality

OpsPilotAI follows an incremental test-driven development approach.

### Run Backend Tests

From the project root:

```bash
cd backend
python -m pytest -v
```

### Run Tests with Coverage Enforcement

```bash
python -m pytest \
  --cov=app \
  --cov-report=term-missing \
  --cov-fail-under=100 \
  -v
```

### Verify Linting and Formatting

From the project root:

```bash
python -m ruff check --config backend/pyproject.toml backend/ scripts/

python -m ruff format --config backend/pyproject.toml --check backend/ scripts/
```

### Automated Container Smoke Testing

Stop the normal Compose application before running the smoke test.

```bash
docker compose down
python scripts/container_smoke_test.py
```

The smoke test verifies:

- Docker Compose configuration
- Docker image build and container startup
- Application health
- Non-root execution and restricted Linux capabilities
- Container log rotation
- Production environment configuration
- Python dependency consistency
- HTTP responses and request correlation IDs
- Structured logging and sensitive query parameter exclusion
- Graceful shutdown
- Container and network cleanup

Each smoke test execution uses a unique Docker Compose project name.

### Current Verification Results

| Verification                        | Result     |
| ----------------------------------- | ---------- |
| Backend tests                       | 57 passing |
| Application statement coverage      | 100%       |
| Container smoke test checks         | 12 passing |
| Ruff linting                        | Passing    |
| Ruff formatting                     | Passing    |
| Linux ARM64 container compatibility | Verified   |
| Linux AMD64 container compatibility | Verified   |
| CI failure detection                | Verified   |
| PostgreSQL smoke test checks | 24 passing |
| PostgreSQL authentication | SCRAM-SHA-256 verified |
| Database privilege separation | Verified |
| Unauthorized SQL operations | 11 rejected |
| Inter-container database connectivity | Verified |
| Database persistence | Verified |

## Dependency Management

OpsPilotAI uses Python 3.12.16 with explicitly pinned direct and transitive dependencies.

- `backend/requirements.txt`: Production dependencies
- `backend/requirements-dev.txt`: Production and development dependencies
- Docker uses a digest-pinned Python base image

Dependency updates should be deliberate and verified through the backend test suite, Docker smoke tests, and GitHub Actions CI.

## Continuous Integration

GitHub Actions automatically verifies pushes to `main` and pull requests targeting `main`.

The workflow consists of two independent jobs.

### Backend Quality and Tests

- Python environment setup
- Dependency installation and consistency verification
- Ruff linting
- Ruff formatting
- Pytest unit and integration tests
- 100% statement coverage enforcement

### Docker Build and Smoke Tests

- Docker environment verification
- Docker Compose configuration validation
- Linux AMD64 image build
- Automated container smoke testing
- Container architecture verification
- PostgreSQL initialization script verification
- Automated PostgreSQL infrastructure smoke testing
- Database authentication and permission verification
- Database persistence and network connectivity verification

The CI pipeline has also been tested against an intentionally failing test on a temporary branch to verify regression detection.

## Development Roadmap

| Phase   | Description                                      | Status             |
| ------- | ------------------------------------------------ | ------------------ |
| Phase 1 | Project foundation, logging, Docker and CI       | Complete           |
| Phase 2 | DevOps infrastructure sandbox                    | In progress        |
| Phase 3 | Incident detection and evidence collection       | Planned            |
| Phase 4 | Agentic investigation and root cause analysis    | Planned            |
| Phase 5 | Remediation planning and human approval          | Planned            |
| Phase 6 | Controlled execution and recovery verification   | Planned            |
| Phase 7 | Agent evaluation and benchmarking                | Planned            |
| Phase 8 | Dashboard, deployment and portfolio presentation | Planned            |

## Project Status

OpsPilotAI is currently under active development.

The application foundation, structured logging system, container infrastructure, automated testing, and continuous integration pipeline have been implemented. Infrastructure monitoring, incident investigation, and agentic remediation capabilities will be introduced incrementally in subsequent development phases.
