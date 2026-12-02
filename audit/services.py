import json
import re

from .models import AuditLog

SENSITIVE_PATTERN = re.compile(
    r"(?i)(password|passwd|token|secret|authorization|api[_-]?key|"
    r"card|card[_-]?number|cvv|cvc)\s*[:=]\s*\S+"
)

BEARER_PATTERN = re.compile(r"(?i)bearer\s+\S+")

SENSITIVE_KEYS = {
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "card",
    "card_number",
    "cardnumber",
    "cvv",
    "cvc",
}


def _redact_obj(value):
    if isinstance(value, dict):
        return {
            key: (
                "[REDACTED]"
                if str(key).lower() in SENSITIVE_KEYS
                else _redact_obj(item)
            )
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [_redact_obj(item) for item in value]

    return value


def sanitize_summary(summary):
    """
    Redact secrets from a free-text or JSON summary. Regex is a fallback, not
    a guarantee; callers must pass descriptive summaries, never raw payloads.
    """

    if not summary:
        return ""

    text = str(summary)

    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        data = None

    if data is not None:
        return json.dumps(_redact_obj(data), ensure_ascii=False)

    text = BEARER_PATTERN.sub("Bearer [REDACTED]", text)
    text = SENSITIVE_PATTERN.sub(r"\1: [REDACTED]", text)

    return text


def record_audit(
    *,
    actor=None,
    action,
    entity,
    entity_id="",
    summary="",
    ip_address=None,
):
    """
    Central audit writer. The summary is sanitized before storage.
    """

    return AuditLog.objects.create(
        actor=actor,
        action=action,
        entity=entity,
        entity_id=str(entity_id or ""),
        summary=sanitize_summary(summary),
        ip_address=ip_address,
    )