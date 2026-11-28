"""Telegram adapter against httpx.MockTransport: request shape, errors, and the token never shown."""
import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from modules.proc_contracts.adapters import telegram
from modules.proc_contracts.notify import NotificationFailed

TOKEN = "123456789:AAFakeTokenForTests_only-xyz"


def notifier(handler, chats=None):
    return telegram.TelegramNotifier(SecretStr(TOKEN), chats or {"director_general": "-10042"},
                                     transport=httpx.MockTransport(handler))


def test_send_posts_plain_text_to_the_role_chat():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    notifier(handler).send("director_general", "Rassed · Escalade")
    (req,) = seen
    assert req.method == "POST" and req.url.path == f"/bot{TOKEN}/sendMessage"
    body = json.loads(req.content)
    assert body == {"chat_id": "-10042", "text": "Rassed · Escalade", "disable_web_page_preview": True}


@pytest.mark.parametrize("response, reason", [
    (httpx.Response(401, json={"ok": False, "description": "Unauthorized"}), "HTTP 401"),
    (httpx.Response(200, json={"ok": False}), "telegram_not_ok"),
    (httpx.Response(200, text="not json"), "telegram_not_ok"),
])
def test_errors_carry_a_safe_reason(response, reason):
    with pytest.raises(NotificationFailed) as e:
        notifier(lambda r: response).send("director_general", "x")
    assert e.value.reason == reason and TOKEN not in str(e.value)


def test_network_error_never_shows_the_token():
    def handler(request):
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    with pytest.raises(NotificationFailed) as e:
        notifier(handler).send("director_general", "x")
    assert e.value.reason == "ConnectError"
    assert TOKEN not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__


def test_unknown_role_is_refused_without_a_request():
    calls = []
    with pytest.raises(NotificationFailed, match="no_chat_for_role"):
        notifier(lambda r: calls.append(r) or httpx.Response(200, json={"ok": True})).send("auditor", "x")
    assert calls == []


def test_httpx_request_log_masks_the_token(caplog):
    with caplog.at_level(logging.INFO, logger="httpx"):
        notifier(lambda r: httpx.Response(200, json={"ok": True})).send("director_general", "x")
    assert "sendMessage" in caplog.text            # the request is logged...
    assert TOKEN not in caplog.text and "123456789:" not in caplog.text   # ...without the token


def test_parse_chat_ids_skips_malformed_entries_without_their_value(caplog):
    with caplog.at_level(logging.WARNING):
        got = telegram.parse_chat_ids(" director_general = 123 , broken, procurement_officer=-100456,=9,")
    assert got == {"director_general": "123", "procurement_officer": "-100456"}
    assert "broken" not in caplog.text and caplog.text.count("ignored") == 2


def test_from_settings_needs_a_token_and_a_chat():
    s = lambda **kw: telegram.TelegramSettings(_env_file=None, **kw)
    assert telegram.from_settings(s()) is None
    assert telegram.from_settings(s(telegram_bot_token="  ", telegram_chat_ids="director_general=1")) is None
    assert telegram.from_settings(s(telegram_bot_token=TOKEN, telegram_chat_ids="")) is None
    n = telegram.from_settings(s(telegram_bot_token=TOKEN, telegram_chat_ids="director_general=1"))
    assert n is not None and n.roles() == {"director_general"}
    assert TOKEN not in repr(s(telegram_bot_token=TOKEN))                    # SecretStr
    assert telegram.web_base_url(s(web_base_url=" https://x.test/ ")) == "https://x.test"
