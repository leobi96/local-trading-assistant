import logging

from local_trading_assistant.logging_config import SecretRedactionFilter
from local_trading_assistant.security import redact_secrets


def test_known_secret_is_never_returned():
    secret = "very-sensitive-value"
    assert secret not in redact_secrets(f"falló {secret}", [secret])


def test_key_value_secret_is_redacted():
    assert "abc123" not in redact_secrets("api_key=abc123")


def test_logging_filter_removes_secrets():
    record = logging.LogRecord(
        "test", logging.ERROR, __file__, 1, "password=my-secret", (), None
    )
    SecretRedactionFilter().filter(record)
    assert "my-secret" not in record.getMessage()
