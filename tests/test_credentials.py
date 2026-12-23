from local_trading_assistant.security_credentials import (
    ExchangeCredentials,
    SandboxCredentialStore,
    TelegramCredentialStore,
)


def test_credentials_use_keyring_and_are_masked(monkeypatch):
    values = {}

    monkeypatch.setattr(
        "keyring.set_password",
        lambda service, username, password: values.__setitem__(
            (service, username), password
        ),
    )
    monkeypatch.setattr(
        "keyring.get_password",
        lambda service, username: values.get((service, username)),
    )

    def delete(service, username):
        values.pop((service, username), None)

    monkeypatch.setattr("keyring.delete_password", delete)
    store = SandboxCredentialStore("test")
    store.save(
        ExchangeCredentials(
            api_key="1234567890abcdef",
            secret="super-secret",
        )
    )
    loaded = store.load()
    assert loaded.api_key == "1234567890abcdef"
    assert loaded.secret == "super-secret"
    assert store.masked_key() == "1234…cdef"
    store.delete()
    assert store.load() is None


def test_telegram_token_uses_keyring_and_is_masked(monkeypatch):
    values = {}
    monkeypatch.setattr(
        "keyring.set_password",
        lambda service, username, password: values.__setitem__(
            (service, username), password
        ),
    )
    monkeypatch.setattr(
        "keyring.get_password",
        lambda service, username: values.get((service, username)),
    )
    monkeypatch.setattr(
        "keyring.delete_password",
        lambda service, username: values.pop((service, username), None),
    )
    store = TelegramCredentialStore()
    token = "123456789:abcdefghijklmnopqrstuvwxyz"
    store.save_token(token)
    store.save_chat_id("987654321")
    assert store.load().token == token
    assert store.load().chat_id == "987654321"
    assert token not in store.masked_token()
    store.delete()
    assert store.load() is None
