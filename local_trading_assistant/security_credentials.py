from __future__ import annotations

from dataclasses import dataclass

import keyring

from local_trading_assistant.core.exceptions import ConfigurationError


@dataclass(frozen=True)
class ExchangeCredentials:
    api_key: str
    secret: str
    password: str | None = None


@dataclass(frozen=True)
class TelegramCredentials:
    token: str
    chat_id: str | None = None


class SandboxCredentialStore:
    """Guarda secretos únicamente en el administrador seguro del sistema."""

    def __init__(self, exchange_id: str) -> None:
        self.service = f"local-trading-assistant:{exchange_id}:sandbox"

    def save(self, credentials: ExchangeCredentials) -> None:
        keyring.set_password(self.service, "api_key", credentials.api_key)
        keyring.set_password(self.service, "secret", credentials.secret)
        if credentials.password:
            keyring.set_password(self.service, "password", credentials.password)
        else:
            try:
                keyring.delete_password(self.service, "password")
            except keyring.errors.PasswordDeleteError:
                pass

    def load(self) -> ExchangeCredentials | None:
        api_key = keyring.get_password(self.service, "api_key")
        secret = keyring.get_password(self.service, "secret")
        if not api_key or not secret:
            return None
        return ExchangeCredentials(
            api_key=api_key,
            secret=secret,
            password=keyring.get_password(self.service, "password"),
        )

    def delete(self) -> None:
        for username in ("api_key", "secret", "password"):
            try:
                keyring.delete_password(self.service, username)
            except keyring.errors.PasswordDeleteError:
                pass

    def masked_key(self) -> str | None:
        credentials = self.load()
        if credentials is None:
            return None
        key = credentials.api_key
        if len(key) <= 8:
            return "****"
        return f"{key[:4]}…{key[-4:]}"


class TelegramCredentialStore:
    """Guarda el token y chat de Telegram en el almacén seguro de Windows."""

    service = "local-trading-assistant:telegram"

    def save_token(self, token: str) -> None:
        token = token.strip()
        if ":" not in token or len(token) < 25:
            raise ConfigurationError("El token de Telegram no tiene un formato válido.")
        keyring.set_password(self.service, "bot_token", token)

    def save_chat_id(self, chat_id: str | int) -> None:
        value = str(chat_id).strip()
        if not value.lstrip("-").isdigit():
            raise ConfigurationError("El identificador del chat no es válido.")
        keyring.set_password(self.service, "chat_id", value)

    def load(self) -> TelegramCredentials | None:
        token = keyring.get_password(self.service, "bot_token")
        if not token:
            return None
        return TelegramCredentials(
            token=token,
            chat_id=keyring.get_password(self.service, "chat_id"),
        )

    def delete(self) -> None:
        for username in ("bot_token", "chat_id"):
            try:
                keyring.delete_password(self.service, username)
            except keyring.errors.PasswordDeleteError:
                pass

    def masked_token(self) -> str | None:
        credentials = self.load()
        if credentials is None:
            return None
        token = credentials.token
        if len(token) <= 10:
            return "****"
        return f"{token[:5]}…{token[-4:]}"
