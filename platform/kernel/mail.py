"""Generic SMTP sender, configured in `.env` only (SMTP_*). Imports no module.

Failures raise `MailFailed` carrying only the exception class name: smtplib errors can hold the server's reply,
which may echo the recipient. Nothing here logs an address, a password or a body.
"""
import logging
import smtplib
import ssl
from email.message import EmailMessage
from functools import lru_cache
from typing import Literal, Protocol

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT

log = logging.getLogger(__name__)

ENV_NAMES: tuple[str, ...] = (
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "SMTP_FROM",
    "SMTP_TLS",
    "SMTP_TIMEOUT_SECONDS",
)


class MailSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SMTP_", env_file=REPO_ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )

    host: str = ""
    port: int = Field(587, ge=1, le=65535)
    user: str = ""
    password: SecretStr = SecretStr("")
    from_address: str = Field("", validation_alias="SMTP_FROM")
    tls: Literal["starttls", "ssl", "none"] = "starttls"
    timeout_seconds: float = Field(10, ge=1, le=60)


@lru_cache
def get_mail_settings() -> MailSettings:
    return MailSettings()


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


class MailFailed(RuntimeError):
    """A message could not be sent; the text is the exception class name only."""


class SmtpMailer:
    def __init__(self, settings: MailSettings) -> None:
        self._s = settings

    def send(self, to: str, subject: str, body: str) -> None:
        s = self._s
        client = None
        try:
            msg = EmailMessage()
            msg["From"] = s.from_address
            msg["To"] = to
            msg["Subject"] = subject
            msg.set_content(body, charset="utf-8")
            if s.tls == "ssl":
                client = smtplib.SMTP_SSL(
                    s.host, s.port, timeout=s.timeout_seconds, context=ssl.create_default_context()
                )
            else:
                client = smtplib.SMTP(s.host, s.port, timeout=s.timeout_seconds)
                if s.tls == "starttls":
                    client.starttls(context=ssl.create_default_context())
            if s.user:
                client.login(s.user, s.password.get_secret_value())
            client.send_message(msg)
        except Exception as exc:
            raise MailFailed(type(exc).__name__) from None
        finally:
            if client is not None:
                try:
                    client.quit()
                except Exception:
                    pass


def default_mailer() -> Mailer | None:
    """The configured SMTP mailer, or None when sending is not configured (or the settings are unusable)."""
    try:
        s = get_mail_settings()
    except ValidationError as exc:
        fields = ", ".join(sorted({".".join(str(p) for p in err["loc"]) for err in exc.errors()}))
        log.warning("SMTP settings are malformed (%s); invitation e-mails are not sent", fields)
        return None
    if not s.host or not s.from_address:
        return None
    if s.user and s.tls == "none":
        log.warning("SMTP_USER is set with SMTP_TLS=none; credentials are never sent in clear, e-mail is disabled")
        return None
    return SmtpMailer(s)


class RecordingMailer:
    """Test double: keeps what it was asked to send, or fails on demand."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, body: str) -> None:
        if self.fail:
            raise MailFailed("RecordingMailer")
        self.sent.append((to, subject, body))
