from __future__ import annotations

import logging
from pathlib import Path

from local_trading_assistant.security import redact_secrets


class SecretRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_secrets(record.getMessage())
        record.args = ()
        return True


def configure_logging() -> None:
    Path("logs").mkdir(exist_ok=True)
    handler = logging.FileHandler("logs/local_trading_assistant.log", encoding="utf-8")
    handler.addFilter(SecretRedactionFilter())
    handler.setFormatter(
        logging.Formatter("%(asctime)sZ | %(levelname)s | %(name)s | %(message)s")
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(item, logging.FileHandler) for item in root.handlers):
        root.addHandler(handler)
