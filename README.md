## Running with Docker

### Prerequisites

- Docker Engine or Docker Desktop
- Docker Compose with support for `--wait`
- Python 3.12 for running the automated smoke test

### Build and start the application

```bash
docker compose up -d --build --wait
```

The API is available at:

- Health endpoint: http://127.0.0.1:8001/health
- Swagger documentation: http://127.0.0.1:8001/docs
- OpenAPI schema: http://127.0.0.1:8001/openapi.json

### Container status and logs

```bash
docker compose ps
docker compose logs -f api
```

### Stop the application

```bash
docker compose down
```

### Automated container smoke testing

Stop the normal Compose application before running the smoke test.

```bash
docker compose down
python scripts/container_smoke_test.py
```

The smoke test verifies:

- Docker image build and container startup
- Application health
- Non-root execution and restricted Linux capabilities
- Production environment configuration
- Python dependency consistency
- HTTP responses and request correlation IDs
- Structured logging and sensitive query parameter exclusion
- Graceful shutdown
- Container and network cleanup

Each smoke test execution uses a unique Docker Compose project name.

### Container security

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
