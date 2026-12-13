# OpsPilotAI

**Agentic DevOps and SRE intelligence with evidence-grounded investigation, human-authorized remediation, and independent recovery verification.**

[![CI](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ribhupramanik/OpsPilotAI/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12.16-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688)
![React](https://img.shields.io/badge/React-TypeScript-149ECA)
![LangGraph](https://img.shields.io/badge/LangGraph-Agentic_AI-3178C6)
![Tests](https://img.shields.io/badge/Regular_tests-3704_passed-brightgreen)
![Coverage](https://img.shields.io/badge/Application_statement_coverage-100%25-brightgreen)

OpsPilotAI detects operational incidents from real telemetry, uses an LLM to investigate potential causes and propose evidence-linked actions, and separates AI recommendations from deterministic authorization and execution. It runs against an isolated order-processing sandbox with configurable operational faults.

Unlike a monitoring dashboard that only reports alerts, OpsPilotAI connects detection, investigation, remediation review, controlled execution, and verification into a persistent operator workflow.

> **Deployment scope:** A production-inspired engineering portfolio project for a controlled local sandbox. It is not a production-ready autonomous infrastructure administrator. State-changing remediation is restricted to the demo service and requires explicit human approval.

## Highlights

- **Real observability:** Prometheus request counters, error rates and latency histograms; structured logs collected through Grafana Alloy and queried with Loki.
- **Autonomous incident monitoring:** Periodic detection, deduplication, severity escalation and conservative automatic incident resolution.
- **Agentic investigation:** LangGraph workflows with bounded telemetry tools, structured reports, evidence references, hypotheses and limitations.
- **Policy-controlled remediation:** An allowlisted action catalogue, deterministic risk classification and rejection of invalid or unsupported plans.
- **Human authorization:** Review fingerprints bind approval to the exact plan; execution revalidates authorization and current fault identity.
- **Durable execution safety:** Diagnostic actions precede reset; a persisted reset intent and conditional instance/generation check guard state changes.
- **Independent recovery:** A separate worker evaluates fresh post-reset telemetry, persists attempts, and reconciles interrupted or expired claims without blindly repeating resets.
- **Operator console:** React and TypeScript UI for dashboard metrics, incidents, investigation history, remediation review, execution results and recovery evidence.
- **Reproducible local infrastructure:** Docker Compose, Alembic migrations, a tested lifecycle CLI, restricted service credentials and automated quality checks.

## Application Showcase

### Operator Console

![OpsPilotAI operations overview](docs/screenshots/overview.png)

The operator console provides a unified view of operational incidents, AI investigations, remediation proposals and recovery status.

### Verified Recovery

![Independent recovery verification](docs/screenshots/recovery.png)

In a controlled high-latency sandbox incident, OpsPilotAI successfully executed all four approved actions and independently verified recovery.

| Metric | Before remediation | After remediation |
|---|---:|---:|
| P95 request latency | 1,475 ms | 4.75 ms |
| Request throughput | 0.80 req/s | 3.93 req/s |
| HTTP error rate | 0% | 0% |

The observed P95 latency reduction was approximately **99.68%** in this controlled sandbox run. These results are not production performance benchmarks.

**[View the complete application screenshot gallery](docs/screenshots/README.md)** — including AI investigation, Prometheus and Loki evidence, fingerprint-bound authorization, conditional fault reset and Grafana observability.

## Quick start

### Prerequisites

- Git, Bash, Docker Desktop or Docker Engine, and Docker Compose v2 with `--wait` support.
- Node.js 24 (tested with 24.21.0) and npm for the frontend.
- Python 3.12 (tested with 3.12.16) for local development, evaluation and the configuration helper below.
- A valid Groq API key with access to the configured model.
- Available localhost ports: 3000, 3100, 5173, 5433, 8001, 8002 and 9090.

### 1. Clone and configure

```bash
git clone https://github.com/ribhupramanik/OpsPilotAI.git
cd OpsPilotAI
test -f .env || cp .env.example .env
chmod 600 .env
```

For a **fresh deployment only**, generate distinct random credentials for the empty password/token fields. This helper preserves already populated fields and never prints secret values:

```bash
python3.12 - <<'PY'
from pathlib import Path
from secrets import token_urlsafe

path = Path('.env')
keys = {
    'OPSPILOT_POSTGRES_PASSWORD',
    'OPSPILOT_POSTGRES_MIGRATOR_PASSWORD',
    'OPSPILOT_POSTGRES_APP_PASSWORD',
    'OPSPILOT_REDIS_PASSWORD',
    'OPSPILOT_DEMO_FAULT_TOKEN',
    'OPSPILOT_GRAFANA_ADMIN_PASSWORD',
    'OPSPILOT_OPERATOR_TOKEN',
}
lines = []
for line in path.read_text().splitlines():
    key, sep, value = line.partition('=')
    if sep and not value.strip():
        if key in keys:
            line = f'{key}={token_urlsafe(48)}'
        elif key == 'OPSPILOT_OPERATOR_REVIEWER_ID':
            line = f'{key}=local-operator'
    lines.append(line)
path.write_text('\n'.join(lines) + '\n')
PY
```

Open `.env` in your editor and populate `GROQ_API_KEY`. Keep `OPSPILOT_LLM_MODEL=openai/gpt-oss-20b` unless choosing another model supported by the application. The Compose configuration enables PostgreSQL and Redis and supplies container-network endpoints automatically; the standalone defaults in `.env.example` are not the full-stack runtime settings.

Never commit `.env`, paste credentials into issues, or publish them in screenshots. If reusing existing PostgreSQL or Grafana volumes, retain their existing credentials: changing environment variables does not automatically rotate initialized database or Grafana passwords.

### 2. Start the stack

```bash
./opspilot start
./opspilot status
curl -fsS http://127.0.0.1:8001/ready
```

The CLI validates Compose configuration quietly, builds the shared backend image, starts the infrastructure and waits for service startup/health checks. The migration container should exit successfully. Readiness should report:

```json
{"status":"ready","service":"opspilot-api","database":"available","redis":"available"}
```

### 3. Start the frontend

In another terminal, from the repository root:

```bash
cd frontend
npm ci
npm run dev
```

Open **http://127.0.0.1:5173** and connect with `OPSPILOT_OPERATOR_TOKEN` from your local `.env`. The Vite development proxy forwards `/api/` requests to the backend. The operator token is held in memory, not persisted in browser storage; reconnect after a full page reload if necessary.

### Service endpoints

| Service | Local URL |
| --- | --- |
| Operator console | http://127.0.0.1:5173 |
| Backend health | http://127.0.0.1:8001/health |
| Backend readiness | http://127.0.0.1:8001/ready |
| API documentation | http://127.0.0.1:8001/docs |
| Demo service | http://127.0.0.1:8002/health |
| Prometheus | http://127.0.0.1:9090 |
| Loki readiness | http://127.0.0.1:3100/ready |
| Grafana | http://127.0.0.1:3000 |

Grafana starts with the `admin` account and the configured password on a fresh volume. The operational dashboard and data sources are provisioned automatically. PostgreSQL is bound to `127.0.0.1:5433`; Redis is internal-only.

### Stack management

| Command | Description |
| --- | --- |
| `./opspilot start` | Build and start the complete stack |
| `./opspilot status` | Inspect service and migration status |
| `./opspilot logs monitor` | Read the latest monitoring logs |
| `./opspilot logs recovery` | Read the latest recovery worker logs |
| `./opspilot logs api` | Read the latest API logs |
| `./opspilot build --no-cache` | Rebuild, including fresh Debian security updates |
| `./opspilot stop` | Stop services while retaining persistent data |

Stop Vite separately with Ctrl+C. Do not run `docker compose down --volumes` against the persistent sandbox unless intentional data deletion is required.

## Architecture

```mermaid
flowchart LR
    Operator[Local operator] --> UI[React operator console]
    UI -->|Authenticated HTTP via Vite proxy| API[FastAPI control plane]
    subgraph Control[Control plane]
        API --> Agent[LangGraph investigation and planner]
        API --> Policy[Approval and deterministic execution policy]
        Agent --> PG[(PostgreSQL)]
        Policy --> PG
        API --> Redis[(Redis)]
        Monitor[Monitoring worker] --> PG
        Recovery[Independent recovery worker] --> PG
        Migrate[Alembic migrations] --> PG
    end
    Agent -->|Structured inference| Groq[Groq LLM]
    subgraph Sandbox[Observability sandbox]
        Workload[Controlled workload] --> Demo[Demo order API]
        Prom[Prometheus] -->|Scrape metrics| Demo
        Demo --> Logs[(Structured log files)]
        Logs --> Alloy[Grafana Alloy]
        Alloy --> Loki[Loki]
        Grafana[Grafana] --> Prom
        Grafana --> Loki
    end
    Monitor --> Prom
    Monitor --> Loki
    Agent --> Prom
    Agent --> Loki
    Policy -->|Diagnostics and conditional fault reset| Demo
    Policy --> Prom
    Policy --> Loki
    Recovery -->|Fresh verification evidence| Prom
    Recovery --> Demo
```

API, monitor and recovery services bridge the control and sandbox networks as needed. PostgreSQL and Redis remain on the control network; the demo and observability services use the sandbox network. The database migration service runs once. Redis is not the source of truth for persisted investigation or execution records.

### Incident-to-recovery workflow

```mermaid
flowchart TD
    A[Periodic metric collection] --> B{Incident detected?}
    B -->|No| C[Continue monitoring]
    B -->|Yes| D[Persist or update incident]
    D --> E[Operator starts investigation]
    E --> F[LangGraph retrieves metrics and logs]
    F --> G[Structured report with evidence and limitations]
    G --> H[Operator requests remediation plan]
    H --> I{Deterministic policy validation}
    I -->|Rejected or abstained| J[Record outcome and review manually]
    I -->|Valid diagnostic plan| K[Review diagnostic recommendations]
    I -->|State-changing plan| L{Human approval of exact fingerprint}
    L -->|Rejected| J
    L -->|Approved| M[Revalidate authorization and run diagnostics]
    M --> N{Fresh evidence and fault identity valid?}
    N -->|No| J
    N -->|Yes| O[Persist reset intent and conditionally reset sandbox fault]
    O --> P[Persist acknowledgement and await recovery]
    P --> Q[Independent worker verifies fresh recovery evidence]
    Q --> R[Persist recovery outcome or reconcile uncertainty]
    R --> S[Monitor resolves eligible incident after sustained health]
```

The LLM does not receive unrestricted shell execution or production credentials. A generated plan is not authorization, an accepted execution is not proof of recovery, and an incident is not closed merely because an endpoint responds.

## Try the sandbox workflow

Use only the supplied local demo API. No external infrastructure is required. Ensure the stack is ready and the operator console is connected.

### Generate a healthy baseline

From the repository root:

```bash
docker run --rm \
  --network opspilot_sandbox \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  --memory 64m --cpus 0.25 \
  --entrypoint python opspilot-api:dev \
  -m app.demo --requests 600 --interval 0.25
```

The generator prints a JSON summary when finished. A normal run should return 600 HTTP 200 responses and zero transport errors. The `demo-workload` Compose profile is also available for controlled traffic generation.

### Simulate high latency

The following helper reads the local fault-control token without displaying it or placing it in a command-line argument. Run it from the root with Python 3.12:

```bash
python3.12 - <<'PY'
import json
from pathlib import Path
from urllib.request import Request, urlopen

values = dict(
    line.split('=', 1)
    for line in Path('.env').read_text().splitlines()
    if '=' in line and not line.lstrip().startswith('#')
)
token = values['OPSPILOT_DEMO_FAULT_TOKEN'].strip().strip('"\'')
request = Request(
    'http://127.0.0.1:8002/internal/faults',
    data=json.dumps({'mode': 'high_latency'}).encode(),
    headers={'Content-Type': 'application/json', 'X-Demo-Fault-Token': token},
    method='POST',
)
with urlopen(request, timeout=5) as response:
    print(response.read().decode())
PY
```

Run the workload command again in a separate terminal and keep traffic available during investigation and recovery. With the simulated latency, each sequential request can take about one additional second; the generator may therefore run much longer than the healthy baseline. Other supported fault modes are `error_rate` and `dependency_failure`.

In the console:

1. Open the detected incident and start an investigation.
2. Inspect the evidence, hypotheses, model outcome and limitations.
3. Request a remediation plan and review its actions, risk and evidence.
4. If a valid state-changing plan is produced, review the authorization snapshot and explicitly approve it only if appropriate for the current sandbox fault.
5. Start execution and inspect the persisted diagnostic/reset results and independent recovery evidence.
6. Continue normal workload traffic long enough for monitoring to resolve the incident.

The model may fail, abstain or propose only diagnostics; this is not a scripted guarantee of reset. Do not repeatedly submit requests whose prior outcomes are uncertain. If the agent does not produce an eligible reset plan, review the evidence or restore the sandbox manually by repeating the fault-control helper with `mode` set to `normal`. Manual restoration is not an agent-executed remediation result and changes the fault generation, invalidating old bindings.

### Why incidents may remain open when the service is reachable

The monitor runs every 15 seconds by default. For a healthy detection it requires all metrics, at least 0.2 requests per second, availability of 1, error rate below 10%, and P95 latency below 0.5 seconds. Eligible incidents resolve only after at least 60 seconds of continuous healthy observations, with bounded observation gaps and no active associated remediation execution.

Without workload traffic, request rate, error rate and latency may be unavailable. The monitor deliberately reports `insufficient_evidence` rather than treating liveness as proof of recovery. Generate normal traffic to establish the healthy window; do not delete incident history to clear the dashboard.

## Technology stack

| Area | Implementation |
| --- | --- |
| Backend | Python, FastAPI, Uvicorn, Pydantic, SQLAlchemy, Psycopg, Alembic |
| AI | LangGraph 1.3.3, LangChain Groq integration, structured outputs, GPT-OSS 20B via Groq by default |
| Frontend | React, TypeScript, Vite, Tailwind CSS, TanStack Query, React Router, Recharts, Zod |
| Persistence | PostgreSQL 16, Redis |
| Observability | Prometheus, Loki, Grafana Alloy, Grafana, PromQL and LogQL |
| Infrastructure | Docker, Docker Compose, Bash lifecycle CLI, GitHub Actions |
| Testing | pytest, pytest-cov, Ruff, Vitest, Testing Library, coverage-v8, Oxlint |

## Engineering verification

Local verification recorded on December 12–13, 2026:

| Check | Result |
| --- | --- |
| Backend regular suite | 2,684 passed, 55 skipped |
| Backend statement coverage | 100% (4,472 measured statements) |
| Frontend suite | 1,020 passed across 20 test files |
| Frontend coverage | 100% statements, branches, functions and lines |
| Selected PostgreSQL, Redis and demo Docker integration tests | 51 passed separately |
| Backend lint and formatting | Passed |
| Frontend lint and production build | Passed |
| Runtime operator authorization | Missing/invalid tokens rejected; valid token accepted |
| Final normal workload verification | 600/600 HTTP 200; zero transport errors |
| Incident closure verification | Open incident automatically resolved after sufficient healthy evidence |

The 3,704 regular passing tests are the combined backend and frontend totals, not a count of distinct end-to-end scenarios. Docker integration tests are separate opt-in runs. Coverage measures exercised code, not the correctness of every possible system behavior. The CI workflow includes backend quality gates and Docker integration checks; frontend gates above were verified locally.

### Observed sandbox recovery

A recorded high-latency remediation run on December 11, 2026 measured:

| Metric | Before reset | After reset |
| --- | ---: | ---: |
| Prometheus-estimated P95 latency | 1.475 s | 0.00475 s |
| Request rate | 0.80 requests/s | 3.93 requests/s |
| HTTP error rate | 0% | 0% |
| Availability | 1 | 1 |

P95 fell by approximately 99.68% in this controlled run. Independent execution recovery completed approximately 77 seconds after reset acknowledgement. These are single-sandbox measurements, not production performance claims or average incident recovery times. P95 is histogram-derived and the before/after samples describe separate observation windows.

### AI evaluation

The replay evaluation harness checks investigation completion, evidence references and integrity, source coverage, limitations, required diagnostic action recall, action precision and deterministic policy compliance. Seven cases cover error rate, latency, dependency symptoms, target unavailability, partial/missing evidence and a confirmed sandbox fault.

With the backend development environment and Groq credentials configured:

```bash
cd backend
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false \
python -m app.evaluation \
  --repetitions 1 \
  --case-delay-seconds 30 \
  --output /tmp/opspilot-evaluation.json
```

The evaluation uses replayed evidence, makes live LLM calls, and does not execute remediation actions. Provider errors, rate limits and unsupported causal claims remain possible. Structural scoring cannot establish factual correctness of LLM reasoning. Small replay comparisons are useful for debugging, not statistical proof of improved accuracy.

## Developer checks

From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
python -m pip check
cd backend
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false \
python -m pytest --cov=app --cov-report=term-missing --cov-fail-under=100
ruff check .
ruff format --check .
```

From the frontend directory:

```bash
npm ci
npm run test:coverage
npm run lint
npm run build
```

Docker integration tests require Docker and may bind the same host ports as the running sandbox. Stop the persistent stack with `./opspilot stop` before running them. Tests use isolated temporary Compose projects. See [CI workflow](.github/workflows/ci.yml) for the supported integration flags and commands.

## Security and limitations

The design uses loopback-only published ports, dedicated database roles, restricted Redis ACLs, operator authentication, a separate fault-control credential, non-root application containers, dropped capabilities and explicit human authorization for state-changing actions. Logs redact common credential patterns. The security audit included Python/npm dependency checks, retained-log scanning, Git history scanning and a custom backend Linux ARM64 image scan.

Five fixable high-severity Debian image findings were remediated. One high-severity Perl source-package advisory remained without a reported fix at audit time; its applicability to the installed `perl-base` binary was not independently established. See [SECURITY.md](SECURITY.md) for the scope, residual finding and reporting guidance. A clean dependency audit does not mean the entire deployment is vulnerability-free.

Other limitations:

- Local shared operator identity rather than production multi-user IAM/RBAC.
- Controlled fault modes and an allowlisted sandbox target, not arbitrary cluster administration.
- LLM reports can contain unsupported hypotheses or fail to produce an eligible plan; deterministic policy is not a truth validator.
- Traffic gaps and unavailable telemetry intentionally prevent automatic incident closure.
- The frontend uses a local Vite development server; a public deployment, TLS termination and production frontend hosting are outside this project's verified scope.
- Security and coverage results are point-in-time observations; third-party images and external providers can change.

## Repository structure

```text
OpsPilotAI/
├── backend/
│   ├── app/
│   │   ├── agents/          # Investigation workflow and LLM integration
│   │   ├── api/             # Protected operator and public health routes
│   │   ├── demo/            # Fault-controlled order service and workload
│   │   ├── evaluation/      # Replay benchmark and scoring
│   │   ├── incidents/       # Detection and incident persistence
│   │   ├── monitoring/      # Periodic monitoring worker
│   │   ├── observability/   # Prometheus and Loki clients
│   │   └── remediation/     # Planning, policy, execution and recovery
│   ├── migrations/
│   ├── tests/
│   └── Dockerfile
├── frontend/               # Operator console and frontend tests
├── infrastructure/         # Database, telemetry and dashboard configuration
├── scripts/                # Infrastructure smoke tests
├── .github/workflows/ci.yml
├── compose*.yaml            # Layered Docker Compose configuration
├── opspilot                 # Tested stack lifecycle CLI
├── .env.example
├── SECURITY.md
└── README.md
```

## Author

Ribhu Pramanik — [GitHub](https://github.com/ribhupramanik)
