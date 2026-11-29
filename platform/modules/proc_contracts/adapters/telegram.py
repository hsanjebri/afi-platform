"""Telegram adapter for the alert notifier port (proc_contracts.notify.Notifier).

One `sendMessage` call per message through the Bot API, plain text (no parse mode, no link preview).
Settings come from the environment or the repo's .env only: TELEGRAM_BOT_TOKEN (secret) and
TELEGRAM_CHAT_IDS ("role=chat_id,role=chat_id", identity role names). The token sits in the request
URL, so it must never reach a log line or an exception message: errors carry only an HTTP status or an
exception class name, and a filter on the `httpx` logger masks the token in its request log.
"""
import logging
import re

import httpx
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT
from modules.proc_contracts.notify import NotificationFailed

log = logging.getLogger(__name__)

_TOKEN_IN_TEXT = re.compile(r"bot\d+:[A-Za-z0-9_-]+")
CAPTION_LIMIT = 1024              # Telegram's caption limit for one document


class TelegramSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore", hide_input_in_errors=True)

    telegram_bot_token: SecretStr | None = None
    telegram_chat_ids: str = ""               # "director_general=123,procurement_officer=-100456"
    telegram_api_base: str = "https://api.telegram.org"
    telegram_timeout_s: float = 10.0
    web_base_url: str = ""                    # the link in each message; empty = no link

    @field_validator("telegram_bot_token", mode="before")
    @classmethod
    def _blank_as_none(cls, v):
        return None if v is None or (isinstance(v, str) and not v.strip()) else v


def parse_chat_ids(raw: str) -> dict[str, str]:
    """"role=chat_id,role=chat_id" -> {role: chat_id}. Malformed entries are skipped with one log line
    that names the entry's position, never its value."""
    out: dict[str, str] = {}
    for i, part in enumerate(p for p in raw.split(",") if p.strip()):
        role, sep, chat = part.partition("=")
        role, chat = role.strip(), chat.strip()
        if not sep or not role or not chat:
            log.warning("TELEGRAM_CHAT_IDS: entry %d ignored (expected role=chat_id)", i + 1)
            continue
        out[role] = chat
    return out


class _MaskToken(logging.Filter):
    """httpx logs every request URL at INFO; the Bot API URL holds the token."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _TOKEN_IN_TEXT.sub("bot***", record.msg)
        if isinstance(record.args, tuple):
            # the URL is an httpx.URL object: mask its text, keep numbers as numbers for %d
            record.args = tuple(a if isinstance(a, (int, float)) else _TOKEN_IN_TEXT.sub("bot***", str(a))
                                for a in record.args)
        return True


_mask = _MaskToken()
for _name in ("httpx", "httpcore"):
    if _mask not in logging.getLogger(_name).filters:
        logging.getLogger(_name).addFilter(_mask)


class TelegramNotifier:
    channel = "telegram"

    def __init__(self, token: SecretStr, chat_ids: dict[str, str], api_base: str = "https://api.telegram.org",
                 timeout_s: float = 10.0, transport: httpx.BaseTransport | None = None):
        self._token = token
        self._chats = dict(chat_ids)
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout_s
        self._transport = transport      # tests pass an httpx.MockTransport

    def roles(self) -> frozenset[str]:
        return frozenset(self._chats)

    def send(self, role: str, text: str) -> None:
        chat = self._chats.get(role)
        if chat is None:
            raise NotificationFailed("no_chat_for_role")
        url = f"{self._api_base}/bot{self._token.get_secret_value()}/sendMessage"
        body = {"chat_id": chat, "text": text, "disable_web_page_preview": True}
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                resp = client.post(url, json=body)
        except httpx.HTTPError as e:     # the message and the request carry the URL: keep the class only
            raise NotificationFailed(type(e).__name__) from None
        if resp.status_code != 200:
            raise NotificationFailed(f"HTTP {resp.status_code}")
        try:
            ok = resp.json().get("ok") is True
        except ValueError:
            ok = False
        if not ok:
            raise NotificationFailed("telegram_not_ok")

    def send_document(self, role: str, filename: str, data: bytes, mime_type: str, caption: str) -> None:
        """One `sendDocument` call (multipart). The caption limit is checked before any I/O."""
        chat = self._chats.get(role)
        if chat is None:
            raise NotificationFailed("no_chat_for_role")
        if len(caption) > CAPTION_LIMIT:
            raise ValueError(f"caption too long: at most {CAPTION_LIMIT} characters")
        url = f"{self._api_base}/bot{self._token.get_secret_value()}/sendDocument"
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                resp = client.post(url, data={"chat_id": chat, "caption": caption},
                                   files={"document": (filename, data, mime_type)})
        except httpx.HTTPError as e:     # the request carries the URL: keep the class only
            raise NotificationFailed(type(e).__name__) from None
        if resp.status_code != 200:
            raise NotificationFailed(f"HTTP {resp.status_code}")
        try:
            ok = resp.json().get("ok") is True
        except ValueError:
            ok = False
        if not ok:
            raise NotificationFailed("telegram_not_ok")


def from_settings(settings: TelegramSettings | None = None) -> TelegramNotifier | None:
    """The configured notifier, or None when the token or every chat id is missing."""
    s = settings or TelegramSettings()
    chats = parse_chat_ids(s.telegram_chat_ids)
    if s.telegram_bot_token is None or not chats:
        return None
    return TelegramNotifier(s.telegram_bot_token, chats, s.telegram_api_base, s.telegram_timeout_s)


def web_base_url(settings: TelegramSettings | None = None) -> str:
    return (settings or TelegramSettings()).web_base_url.strip().rstrip("/")
