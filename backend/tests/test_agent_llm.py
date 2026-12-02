from unittest.mock import patch

import pytest
from pydantic import SecretStr, ValidationError

from app.agents.config import LLMSettings
from app.agents.llm import create_llm

TEST_API_KEY = "gsk_test_credentials_not_real"


@pytest.fixture(autouse=True)
def isolated_llm_environment(monkeypatch):
    for variable in (
        "GROQ_API_KEY",
        "OPSPILOT_LLM_MODEL",
        "OPSPILOT_LLM_TIMEOUT_SECONDS",
        "OPSPILOT_LLM_MAX_TOKENS",
    ):
        monkeypatch.delenv(
            variable,
            raising=False,
        )

    monkeypatch.setenv(
        "GROQ_API_KEY",
        TEST_API_KEY,
    )


def test_default_llm_configuration():
    settings = LLMSettings(_env_file=None)

    assert settings.model == "openai/gpt-oss-20b"
    assert settings.timeout_seconds == 30.0
    assert settings.max_tokens == 4096

    assert isinstance(
        settings.groq_api_key,
        SecretStr,
    )

    assert settings.groq_api_key.get_secret_value() == TEST_API_KEY


def test_llm_environment_overrides(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_LLM_MODEL",
        "openai/gpt-oss-120b",
    )

    monkeypatch.setenv(
        "OPSPILOT_LLM_TIMEOUT_SECONDS",
        "45",
    )

    monkeypatch.setenv(
        "OPSPILOT_LLM_MAX_TOKENS",
        "2048",
    )

    settings = LLMSettings(_env_file=None)

    assert settings.model == "openai/gpt-oss-120b"
    assert settings.timeout_seconds == 45.0
    assert settings.max_tokens == 2048


def test_environment_overrides_dotenv_file(
    monkeypatch,
    tmp_path,
):
    env_file = tmp_path / ".env"

    env_file.write_text(
        "GROQ_API_KEY=gsk_file_test_key\n"
        "OPSPILOT_LLM_TIMEOUT_SECONDS=20\n"
        "OPSPILOT_LLM_MAX_TOKENS=2048\n",
        encoding="utf-8",
    )

    monkeypatch.setenv(
        "OPSPILOT_LLM_TIMEOUT_SECONDS",
        "45",
    )

    settings = LLMSettings(_env_file=env_file)

    assert settings.groq_api_key.get_secret_value() == TEST_API_KEY

    assert settings.timeout_seconds == 45.0
    assert settings.max_tokens == 2048


def test_missing_groq_api_key_is_rejected(
    monkeypatch,
):
    monkeypatch.delenv("GROQ_API_KEY")

    with pytest.raises(ValidationError):
        LLMSettings(_env_file=None)


@pytest.mark.parametrize(
    "api_key",
    ["", "   "],
)
def test_blank_groq_api_key_is_rejected(
    monkeypatch,
    api_key,
):
    monkeypatch.setenv(
        "GROQ_API_KEY",
        api_key,
    )

    with pytest.raises(ValidationError):
        LLMSettings(_env_file=None)


@pytest.mark.parametrize(
    "variable, value",
    [
        ("MODEL", "unsupported-model"),
        ("TIMEOUT_SECONDS", "0"),
        ("TIMEOUT_SECONDS", "61"),
        ("TIMEOUT_SECONDS", "nan"),
        ("MAX_TOKENS", "255"),
        ("MAX_TOKENS", "8193"),
    ],
)
def test_invalid_llm_configuration_is_rejected(
    monkeypatch,
    variable,
    value,
):
    monkeypatch.setenv(
        f"OPSPILOT_LLM_{variable}",
        value,
    )

    with pytest.raises(ValidationError):
        LLMSettings(_env_file=None)


def test_llm_configuration_does_not_expose_api_key():
    settings = LLMSettings(_env_file=None)

    assert TEST_API_KEY not in repr(settings)
    assert TEST_API_KEY not in str(settings)
    assert TEST_API_KEY not in settings.model_dump_json()


def test_llm_factory_uses_explicit_bounded_configuration(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_LLM_TIMEOUT_SECONDS",
        "45",
    )

    monkeypatch.setenv(
        "OPSPILOT_LLM_MAX_TOKENS",
        "2048",
    )

    settings = LLMSettings(_env_file=None)

    with patch("app.agents.llm.ChatGroq") as chat_groq:
        model = create_llm(settings)

    assert model is chat_groq.return_value

    chat_groq.assert_called_once_with(
        model="openai/gpt-oss-20b",
        api_key=settings.groq_api_key,
        base_url="https://api.groq.com",
        temperature=0.0,
        timeout=45.0,
        max_tokens=2048,
        max_retries=0,
    )
