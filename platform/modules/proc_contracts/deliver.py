"""Delivery of the morning briefing to a role (#88): the audio file with the text as caption, else the text.

Same retry and backoff as the alert notifier. An adapter failure never escapes: each role is reported in
`sent` or in `failed` with a safe reason (class name or HTTP status, never a token). Nothing else is sent.
"""
import time
from collections.abc import Callable, Sequence

from modules.proc_contracts.contract import BriefingDelivery, FileSender
from modules.proc_contracts.notify import ATTEMPTS, BACKOFF_S, NotificationFailed, Notifier


def _defaults() -> FileSender | None:
    """The configured Telegram adapter, or None when the token or every chat id is missing."""
    from modules.proc_contracts.adapters import telegram
    return telegram.from_settings(telegram.TelegramSettings())


def _send_with_retry(send: Callable[[str], None], role: str,
                     sleep: Callable[[float], None] = time.sleep) -> str | None:
    """None when sent, else the reason of the last failure (after two retries with backoff)."""
    reason = "unknown"
    for attempt in range(ATTEMPTS):
        try:
            send(role)
            return None
        except NotificationFailed as e:
            reason = e.reason
        except Exception as e:  # an adapter bug must not stop the other roles; class name only
            reason = type(e).__name__
        if attempt < ATTEMPTS - 1:
            sleep(BACKOFF_S[attempt])
    return reason


def _roles(port: object) -> frozenset[str]:
    return port.roles()


def send_briefing(text: str, roles: Sequence[str] = ("director_general",), *, audio: bytes | None = None,
                  filename: str = "briefing.wav", mime_type: str = "audio/wav",
                  sender: FileSender | None = None, notifier: Notifier | None = None,
                  sleep: Callable[[float], None] = time.sleep) -> BriefingDelivery:
    """Send to each role the audio file with `text` as caption when audio is given, else `text` alone.
    Not configured: `configured=False`, kind `none`, nothing tried."""
    if audio is not None:
        if sender is None:
            sender = _defaults()
        if sender is None:
            return BriefingDelivery(configured=False, kind="none")
        port: FileSender | Notifier = sender

        def send(role: str) -> None:
            sender.send_document(role, filename, audio, mime_type, text)
        kind = "audio"
    else:
        if notifier is None:
            notifier = _cast_notifier(_defaults())
        if notifier is None:
            return BriefingDelivery(configured=False, kind="none")
        port = notifier

        def send(role: str) -> None:
            notifier.send(role, text)
        kind = "text"
    delivery = BriefingDelivery(configured=True, kind=kind)  # type: ignore[arg-type]
    known = _roles(port)
    for role in roles:
        if role not in known:
            delivery.failed[role] = "no_chat_for_role"
            continue
        reason = _send_with_retry(send, role, sleep)
        if reason is None:
            delivery.sent.append(role)
        else:
            delivery.failed[role] = reason
    return delivery


def _cast_notifier(port: FileSender | None) -> Notifier | None:
    """The Telegram adapter serves both ports; the text path only needs `send`."""
    return port  # type: ignore[return-value]
