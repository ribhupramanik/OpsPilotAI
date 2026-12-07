from groq import APIError, APIStatusError
from langchain_groq import ChatGroq

from app.agents.config import LLMSettings


def provider_error_detail(error: APIError) -> str:
    if isinstance(error, APIStatusError):
        return f"http_{error.status_code}"

    return "provider_error"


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
