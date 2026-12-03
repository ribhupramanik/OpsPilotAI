from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.operator_auth import require_operator
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)

VALID_TOKEN = "a" * 43
REVIEWER_ID = "local-sandbox-operator"


@pytest.fixture
def operator_settings():
    return OperatorSettings(
        token=VALID_TOKEN,
        reviewer_id=REVIEWER_ID,
        _env_file=None,
    )


@pytest.fixture
def application(operator_settings):
    app = FastAPI()

    app.dependency_overrides[get_operator_settings] = lambda: operator_settings

    @app.get("/protected")
    def protected(
        reviewer_id: Annotated[
            str,
            Depends(require_operator),
        ],
    ):
        return {
            "reviewer_id": reviewer_id,
        }

    return app


def test_operator_settings_load_from_environment(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_OPERATOR_TOKEN",
        VALID_TOKEN,
    )

    monkeypatch.setenv(
        "OPSPILOT_OPERATOR_REVIEWER_ID",
        REVIEWER_ID,
    )

    settings = OperatorSettings(
        _env_file=None,
    )

    assert settings.token.get_secret_value() == VALID_TOKEN

    assert settings.reviewer_id == REVIEWER_ID


def test_operator_settings_hide_token(
    operator_settings,
):
    assert VALID_TOKEN not in repr(operator_settings)

    assert VALID_TOKEN not in (operator_settings.model_dump_json())


@pytest.mark.parametrize(
    "token",
    [
        "",
        "short-token",
        "a" * 129,
        "a" * 43 + " ",
        "a" * 42 + "\n",
        "é" * 43,
    ],
)
def test_operator_settings_reject_invalid_token(
    token,
):
    with pytest.raises(ValidationError):
        OperatorSettings(
            token=token,
            reviewer_id=REVIEWER_ID,
            _env_file=None,
        )


@pytest.mark.parametrize(
    "reviewer_id",
    [
        "",
        "   ",
        " operator-001",
        "operator-001 ",
        "a" * 256,
        "operator\n001",
    ],
)
def test_operator_settings_reject_invalid_reviewer(
    reviewer_id,
):
    with pytest.raises(ValidationError):
        OperatorSettings(
            token=VALID_TOKEN,
            reviewer_id=reviewer_id,
            _env_file=None,
        )


def test_operator_settings_are_cached(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_OPERATOR_TOKEN",
        VALID_TOKEN,
    )

    monkeypatch.setenv(
        "OPSPILOT_OPERATOR_REVIEWER_ID",
        REVIEWER_ID,
    )

    get_operator_settings.cache_clear()

    try:
        first = get_operator_settings()
        second = get_operator_settings()

        assert first is second

    finally:
        get_operator_settings.cache_clear()


def test_operator_auth_accepts_valid_token(
    application,
):
    with TestClient(application) as client:
        response = client.get(
            "/protected",
            headers={
                "Authorization": f"Bearer {VALID_TOKEN}",
            },
        )

    assert response.status_code == 200

    assert response.json() == {
        "reviewer_id": REVIEWER_ID,
    }


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer incorrect-token"},
        {"Authorization": "Basic invalid"},
        {"Authorization": "Bearer " + "b" * 43},
        {"X-Operator-Token": VALID_TOKEN},
    ],
)
def test_operator_auth_rejects_invalid_credentials(
    application,
    headers,
):
    with TestClient(application) as client:
        response = client.get(
            "/protected",
            headers=headers,
        )

    assert response.status_code == 401

    assert response.headers["www-authenticate"] == "Bearer"

    assert response.json() == {
        "detail": "Invalid operator credentials",
    }


def test_operator_auth_ignores_spoofed_identity(
    application,
):
    with TestClient(application) as client:
        response = client.get(
            "/protected",
            headers={
                "Authorization": f"Bearer {VALID_TOKEN}",
                "X-Reviewer-Id": "another-operator",
            },
            params={
                "reviewer_id": "another-operator",
            },
        )

    assert response.status_code == 200

    assert response.json() == {
        "reviewer_id": REVIEWER_ID,
    }


@pytest.mark.parametrize(
    ("token", "reviewer_id"),
    [
        (None, None),
        (None, REVIEWER_ID),
        (VALID_TOKEN, None),
    ],
)
def test_operator_auth_fails_closed(
    application,
    token,
    reviewer_id,
):
    settings = OperatorSettings(
        token=token,
        reviewer_id=reviewer_id,
        _env_file=None,
    )

    application.dependency_overrides[get_operator_settings] = lambda: settings

    with TestClient(application) as client:
        response = client.get(
            "/protected",
            headers={
                "Authorization": f"Bearer {VALID_TOKEN}",
            },
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }
