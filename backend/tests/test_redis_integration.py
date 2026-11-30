import json
import os
import secrets
import subprocess
from uuid import uuid4

import httpx
import pytest

from app.core.config import PROJECT_ROOT

pytestmark = pytest.mark.skipif(
    os.getenv("OPSPILOT_RUN_REDIS_INTEGRATION") != "1",
    reason="Redis integration tests require Docker",
)


@pytest.fixture(scope="module")
def redis_infrastructure():
    project = f"opspilot-redis-integration-{uuid4().hex[:12]}"

    environment = os.environ.copy()

    environment.update(
        {
            "OPSPILOT_POSTGRES_PASSWORD": secrets.token_hex(32),
            "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD": secrets.token_hex(32),
            "OPSPILOT_POSTGRES_APP_PASSWORD": secrets.token_hex(32),
            "OPSPILOT_REDIS_PASSWORD": secrets.token_hex(32),
        }
    )

    def compose(*arguments, capture_output=False):
        return subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                project,
                "-f",
                "compose.yaml",
                "-f",
                "compose.database.yaml",
                "-f",
                "compose.redis.yaml",
                *arguments,
            ],
            cwd=PROJECT_ROOT,
            env=environment,
            check=True,
            text=True,
            capture_output=capture_output,
            timeout=300,
        )

    try:
        compose("config", "--quiet")

        compose(
            "up",
            "-d",
            "--build",
            "--wait",
            "--wait-timeout",
            "90",
            "api",
        )

        yield compose

    finally:
        compose(
            "down",
            "--volumes",
            "--remove-orphans",
        )


def test_redis_container_security_and_operations(
    redis_infrastructure,
):
    compose = redis_infrastructure

    container_id = compose(
        "ps",
        "-q",
        "redis",
        capture_output=True,
    ).stdout.strip()

    assert container_id

    port_bindings = subprocess.run(
        [
            "docker",
            "inspect",
            "--format",
            "{{json .HostConfig.PortBindings}}",
            container_id,
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert json.loads(port_bindings.stdout) in ({}, None)

    compose(
        "exec",
        "-T",
        "redis",
        "sh",
        "-ec",
        'test "$(id -u)" -ne 0',
    )

    compose(
        "exec",
        "-T",
        "api",
        "python",
        "-c",
        """
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import AuthenticationError, NoPermissionError
from redis.retry import Retry

from app.core.redis import create_redis_client
from app.core.redis_config import RedisSettings

settings = RedisSettings()
client = create_redis_client(settings)

try:
    assert client.ping() is True

    assert client.set("opspilot:integration:value", "healthy", ex=60)
    assert client.get("opspilot:integration:value") == "healthy"
    assert 0 < client.ttl("opspilot:integration:value") <= 60

    assert client.set(
        "opspilot:integration:lock",
        "worker-1",
        nx=True,
        ex=60,
    )

    assert not client.set(
        "opspilot:integration:lock",
        "worker-2",
        nx=True,
        ex=60,
    )

    assert client.get("opspilot:integration:lock") == "worker-1"

    try:
        client.set("unauthorized:integration", "value")
    except NoPermissionError:
        pass
    else:
        raise AssertionError("Unauthorized key accepted")

    try:
        client.config_get("maxmemory")
    except NoPermissionError:
        pass
    else:
        raise AssertionError("Administrative command accepted")

    for password in (None, "incorrect-password"):
        unauthorized = Redis(
            host=settings.host,
            port=settings.port,
            password=password,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry=Retry(NoBackoff(), 0),
            protocol=2,
        )

        try:
            unauthorized.ping()
        except AuthenticationError:
            pass
        else:
            raise AssertionError("Unauthorized authentication accepted")
        finally:
            unauthorized.close()

    print("PASS: Redis authentication, ACLs, TTL and atomic operations")

finally:
    try:
        client.delete(
            "opspilot:integration:value",
            "opspilot:integration:lock",
        )
    finally:
        client.close()
""",
    )


def test_containerized_redis_outage_and_recovery(
    redis_infrastructure,
):
    compose = redis_infrastructure

    with httpx.Client(
        base_url="http://127.0.0.1:8001",
        timeout=15,
        trust_env=False,
    ) as client:
        assert client.get("/health").status_code == 200

        response = client.get("/ready")

        assert response.status_code == 200

        assert response.json() == {
            "status": "ready",
            "service": "opspilot-api",
            "database": "available",
            "redis": "available",
        }

        try:
            compose("stop", "redis")

            response = client.get("/ready")

            assert response.status_code == 503

            assert response.json() == {
                "status": "not_ready",
                "service": "opspilot-api",
                "database": "available",
                "redis": "unavailable",
            }

            assert client.get("/health").status_code == 200

        finally:
            compose(
                "up",
                "-d",
                "--wait",
                "--wait-timeout",
                "90",
                "redis",
            )

        response = client.get("/ready")

        assert response.status_code == 200

        assert response.json() == {
            "status": "ready",
            "service": "opspilot-api",
            "database": "available",
            "redis": "available",
        }

        assert client.get("/health").status_code == 200
