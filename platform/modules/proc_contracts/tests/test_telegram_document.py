"""Telegram `sendDocument` (#88): multipart shape, caption limit checked before I/O, token never shown."""
import httpx
import pytest
from pydantic import SecretStr

from modules.proc_contracts.adapters import telegram
from modules.proc_contracts.notify import NotificationFailed

TOKEN = "123456789:AAFakeTokenForTests_only-xyz"
WAV = b"RIFF\x00\x00\x00\x00WAVEfmt fake-audio"


def notifier(handler, chats=None):
    return telegram.TelegramNotifier(SecretStr(TOKEN), chats or {"director_general": "-10042"},
                                     transport=httpx.MockTransport(handler))


def test_send_document_posts_multipart_to_role_chat():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    notifier(handler).send_document("director_general", "briefing.wav", WAV, "audio/wav", "Point du matin")
    (req,) = seen
    assert req.method == "POST" and req.url.path == f"/bot{TOKEN}/sendDocument"
    body = req.content
    assert b'name="chat_id"' in body and b"-10042" in body
    assert b'name="caption"' in body and "Point du matin".encode() in body
    assert b'name="document"; filename="briefing.wav"' in body and WAV in body


def test_caption_1024_ok_1025_rejected_before_io():
    calls = []

    def handler(request: httpx.Request):
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    n = notifier(handler)
    n.send_document("director_general", "briefing.wav", WAV, "audio/wav", "x" * 1024)
    with pytest.raises(ValueError):
        n.send_document("director_general", "briefing.wav", WAV, "audio/wav", "x" * 1025)
    assert len(calls) == 1


def test_document_error_never_shows_token():
    def handler(request):
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    with pytest.raises(NotificationFailed) as e:
        notifier(handler).send_document("director_general", "briefing.wav", WAV, "audio/wav", "x")
    assert e.value.reason == "ConnectError" and TOKEN not in str(e.value) and e.value.__cause__ is None
