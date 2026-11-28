import math
import re

REDACTED = "[REDACTED]"

_UNQUOTED_VALUE = r"""(?:\[REDACTED\]|[^\s&,;#"'<>}\]]+)"""

_QUOTED_VALUE = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""

_URI_CREDENTIALS_PATTERN = re.compile(
    r"""(\b[a-z][a-z0-9+.-]*://)[^/\s@?#"'<>]+@""",
    re.IGNORECASE,
)

_AUTHORIZATION_PATTERN = re.compile(
    r"""(\bauthorization\b["']?\s*[:=]\s*["']?"""
    r"""(?:bearer|basic)[ \t]+)""" + _UNQUOTED_VALUE,
    re.IGNORECASE,
)

_SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"""(\b(?:password|passwd|pwd|api[_-]?key|"""
    r"""access[_-]?token|refresh[_-]?token|"""
    r"""client[_-]?secret|token|secret)\b["']?\s*[:=]\s*)"""
    rf"({_QUOTED_VALUE}|{_UNQUOTED_VALUE})",
    re.IGNORECASE,
)


def _redact_assignment(match: re.Match[str]) -> str:
    prefix, value = match.groups()

    if value.startswith(("'", '"')):
        quote = value[0]
        return f"{prefix}{quote}{REDACTED}{quote}"

    return f"{prefix}{REDACTED}"


def sanitize_text(value: str) -> str:
    value = _URI_CREDENTIALS_PATTERN.sub(
        rf"\g<1>{REDACTED}@",
        value,
    )

    value = _AUTHORIZATION_PATTERN.sub(
        rf"\g<1>{REDACTED}",
        value,
    )

    return _SECRET_ASSIGNMENT_PATTERN.sub(
        _redact_assignment,
        value,
    )


def sanitize_context_value(
    field: str,
    value: object,
) -> str | int | float | None:
    if isinstance(value, bool):
        return None

    if field == "status_code":
        return value if isinstance(value, int) else None

    if field == "duration_ms":
        if isinstance(value, int) or (
            isinstance(value, float) and math.isfinite(value)
        ):
            return value

        return None

    if isinstance(value, str):
        return sanitize_text(value)

    return None
