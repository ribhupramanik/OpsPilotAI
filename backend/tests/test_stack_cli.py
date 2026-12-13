import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

COMPOSE_FILES = (
    "compose.yaml",
    "compose.database.yaml",
    "compose.migrations.yaml",
    "compose.redis.yaml",
    "compose.demo.yaml",
    "compose.prometheus.yaml",
    "compose.loki.yaml",
    "compose.alloy.yaml",
    "compose.grafana.yaml",
    "compose.runtime.yaml",
)


@pytest.fixture
def cli(tmp_path):
    log = tmp_path / "docker.log"
    docker = tmp_path / "docker"

    docker.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$PWD" "$@" >> "$OPSPILOT_TEST_LOG"\n'
        'printf "\\n" >> "$OPSPILOT_TEST_LOG"\n'
        'exit "${OPSPILOT_TEST_DOCKER_EXIT:-0}"\n'
    )

    docker.chmod(0o755)

    def run(*arguments, docker_exit=0):
        environment = {
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "OPSPILOT_TEST_LOG": str(log),
            "OPSPILOT_TEST_DOCKER_EXIT": str(docker_exit),
        }

        result = subprocess.run(
            ["bash", str(ROOT / "opspilot"), *arguments],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
        )

        calls = (
            [entry.splitlines() for entry in log.read_text().strip().split("\n\n")]
            if log.exists()
            else []
        )

        return result, calls

    return run


def compose_call(*arguments):
    command = [
        str(ROOT),
        "compose",
        "--project-name",
        "opspilot",
        "--env-file",
        str(ROOT / ".env"),
    ]

    for filename in COMPOSE_FILES:
        command.extend(["-f", filename])

    return [*command, *arguments]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (("build",), [("build", "api")]),
        (("build", "--no-cache"), [("build", "--no-cache", "api")]),
        (
            ("start",),
            [
                ("config", "--quiet"),
                ("build", "api"),
                (
                    "up",
                    "-d",
                    "--no-build",
                    "--wait",
                    "--wait-timeout",
                    "120",
                ),
            ],
        ),
        (("stop",), [("stop",)]),
        (("status",), [("ps", "-a")]),
        (("logs",), [("logs", "--tail", "100")]),
        (
            ("logs", "api"),
            [("logs", "--tail", "100", "--", "api")],
        ),
    ],
)
def test_stack_commands(cli, arguments, expected):
    result, calls = cli(*arguments)

    assert result.returncode == 0, result.stderr
    assert calls == [compose_call(*command) for command in expected]


@pytest.mark.parametrize("arguments", [(), ("help",), ("--help",)])
def test_help_does_not_invoke_docker(cli, arguments):
    result, calls = cli(*arguments)

    assert result.returncode == 0
    assert "Usage:" in result.stdout
    assert calls == []


@pytest.mark.parametrize(
    "arguments",
    [
        ("unknown",),
        ("stop", "--volumes"),
        ("build", "--invalid"),
        ("start", "api"),
        ("logs", "--follow"),
        ("logs", "api", "redis"),
    ],
)
def test_invalid_commands_do_not_invoke_docker(cli, arguments):
    result, calls = cli(*arguments)

    assert result.returncode == 2
    assert calls == []


def test_start_stops_after_configuration_failure(cli):
    result, calls = cli("start", docker_exit=1)

    assert result.returncode == 1
    assert calls == [compose_call("config", "--quiet")]
