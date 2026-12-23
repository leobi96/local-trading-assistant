from __future__ import annotations

import re
from collections.abc import Iterable

SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_ -]?key|secret|password|token)\s*[=:]\s*([^\s,;]+)"),
)


def redact_secrets(message: object, known_secrets: Iterable[str] = ()) -> str:
    text = str(message)
    for secret in known_secrets:
        if secret:
            text = text.replace(secret, "***REDACTADO***")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(lambda match: f"{match.group(1)}=***REDACTADO***", text)
    return text
