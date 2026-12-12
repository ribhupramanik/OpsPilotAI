from groq import APIError, APIStatusError
from langchain_groq import ChatGroq

from app.agents.config import LLMSettings


def provider_error_detail(error: APIError) -> str:
    if isinstance(error, APIStatusError):
        return f"http_{error.status_code}"

    return "provider_error"


def structured_output_failure_code(error: APIError) -> str | None:
    if not isinstance(error, APIStatusError) or error.status_code != 400:
        return None

    body = error.body

    if not isinstance(body, dict):
        return None

    payload = body.get("error", body)

    if not isinstance(payload, dict):
        return None

    code = payload.get("code")

    if code in ("tool_use_failed", "json_validate_failed"):
        return code

    return None


def create_llm(settings: LLMSettings) -> ChatGroq:
    return ChatGroq(
        model=settings.model,
        api_key=settings.groq_api_key,
        base_url="https://api.groq.com",
        temperature=0.0,
        timeout=settings.timeout_seconds,
        max_tokens=settings.max_tokens,
        max_retries=0,
    )
