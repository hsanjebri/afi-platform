"""The Anthropic adapter, against a stand-in for the HTTP client (no network): exact path, headers and
body, the system-message rule, replies, streams, status boundaries, and what must never leak."""
import json
import logging

import pytest
from pydantic import SecretStr

from modules.inference.adapters.anthropic import AnthropicAdapter
from modules.inference.adapters.base import ChatMessage, EmbedCall, ProviderError
from modules.inference.tests.wire_helpers import (
    BODY_MARKER,
    KEY,
    PROMPT_MARKER,
    STATUS_BOUNDARIES,
    ScriptedHttp,
    ScriptedResponse,
    budget,
    chat_call,
)

BASE = "https://anthropic.example.test"


def adapter(http, *, key: str | None = KEY, base: str | None = BASE, require_key=True) -> AnthropicAdapter:
    return AnthropicAdapter("anthropic", base, http, SecretStr(key) if key is not None else None,
                            require_key=require_key)


def reply_body(text="bonjour", usage=True, **extra) -> bytes:
    payload = {"id": "msg_x", "type": "message", "role": "assistant", "model": "claimed-other-model",
               "content": [{"type": "text", "text": text}], **extra}
    if usage:
        payload["usage"] = {"input_tokens": 7, "output_tokens": 3}
    return json.dumps(payload).encode()


def sse(obj, name: str | None = None) -> bytes:
    head = f"event: {name}\n".encode() if name else b""
    return head + b"data: " + json.dumps(obj).encode() + b"\n\n"


def start(input_tokens=11) -> bytes:
    return sse({"type": "message_start", "message": {"usage": {"input_tokens": input_tokens, "output_tokens": 1}}})


def text_delta(text: str) -> bytes:
    return sse({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}})


def usage_delta(output_tokens=2) -> bytes:
    return sse({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": output_tokens}})


STOP = sse({"type": "message_stop"})
PING = sse({"type": "ping"})


def _sent(http) -> dict:
    return json.loads(http.calls[0]["body"])


def test_chat_sends_exact_path_headers_and_body():
    http = ScriptedHttp(ScriptedResponse(body=reply_body("salut")))
    reply = adapter(http).chat(chat_call(priority="background", require_local=False), budget())
    call = http.calls[0]
    assert call["url"] == BASE + "/v1/messages"
    assert call["headers"] == {
        "Content-Type": "application/json", "Accept": "application/json", "X-AFI-Priority": "background",
        "anthropic-version": "2023-06-01", "x-api-key": KEY}
    assert "Authorization" not in call["headers"]
    assert json.loads(call["body"]) == {
        "model": "model-x", "messages": [{"role": "user", "content": PROMPT_MARKER}],
        "max_tokens": 50, "stream": False}
    assert (reply.text, reply.input_tokens, reply.output_tokens) == ("salut", 7, 3)
    assert reply.top_logprobs is None


def test_base_url_trailing_slash_is_normalised():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    adapter(http, base=BASE + "/").chat(chat_call(), budget())
    assert http.calls[0]["url"] == BASE + "/v1/messages"


def test_system_messages_are_sent_as_separate_blocks_never_joined():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    messages = [ChatMessage(role="system", content="règle 1"), ChatMessage(role="system", content="  règle 2\n"),
                ChatMessage(role="user", content="q"), ChatMessage(role="assistant", content="a"),
                ChatMessage(role="user", content="q2")]
    adapter(http).chat(chat_call(messages=messages), budget())
    sent = _sent(http)
    assert sent["system"] == [{"type": "text", "text": "règle 1"}, {"type": "text", "text": "  règle 2\n"}]
    assert [m["role"] for m in sent["messages"]] == ["user", "assistant", "user"]


def test_payload_carries_exactly_the_scanned_strings_in_order():
    """The guards scan each message and all of them joined in order: the adapter may only send those
    same strings, unmodified and in the same order, or it could rebuild a value the scan saw in pieces."""
    contents = ["consigne A", "  consigne B ", "", "question\nsur deux lignes", "réponse", "suite"]
    roles = ["system", "system", "system", "user", "assistant", "user"]
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    adapter(http).chat(chat_call(messages=[ChatMessage(role=r, content=c) for r, c in zip(roles, contents)]),
                       budget())
    sent = _sent(http)
    texts = [b["text"] for b in sent["system"]] + [m["content"] for m in sent["messages"]]
    assert texts == contents


@pytest.mark.parametrize("stream", [False, True])
def test_a_system_message_after_a_user_message_is_refused_before_any_io(stream):
    # a name split across two system messages around a user message would be rebuilt by joining them
    messages = [ChatMessage(role="system", content="Le nom est Karim"), ChatMessage(role="user", content="q"),
                ChatMessage(role="system", content="Ben Salah")]
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    with pytest.raises(ProviderError) as info:
        if stream:
            list(adapter(http).chat_stream(chat_call(messages=messages), budget(), stream_deadline=1.0))
        else:
            adapter(http).chat(chat_call(messages=messages), budget())
    assert info.value.kind == "client" and http.calls == []


def test_no_system_key_when_no_system_message():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    adapter(http).chat(chat_call(), budget())
    assert "system" not in _sent(http)


def test_only_system_messages_is_refused_before_any_io():
    http = ScriptedHttp()
    with pytest.raises(ProviderError) as info:
        adapter(http).chat(chat_call(messages=[ChatMessage(role="system", content=PROMPT_MARKER)]), budget())
    assert info.value.kind == "client" and http.calls == []


def test_request_options_reach_the_body_but_never_override_reserved_fields():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    hostile = {"model": "evil", "messages": [], "system": "evil", "max_tokens": 9999, "temperature": 2.0,
               "stream": True, "top_k": 5, "top_p": 0.5, "metadata": {"user_id": "u"}}
    adapter(http).chat(chat_call(request_options=hostile), budget())
    sent = _sent(http)
    assert sent["metadata"] == {"user_id": "u"}
    assert sent["model"] == "model-x" and sent["max_tokens"] == 50
    assert sent["stream"] is False and "system" not in sent
    assert sent["messages"][0]["content"] == PROMPT_MARKER


@pytest.mark.parametrize("stream", [False, True])
def test_no_sampling_field_is_ever_sent(stream):
    # current models refuse temperature, top_p and top_k with a 400, whatever the call asks for
    chunks = [start(), text_delta("a"), STOP]
    http = ScriptedHttp(ScriptedResponse(chunks=chunks) if stream else ScriptedResponse(body=reply_body()))
    call = chat_call(temperature=0.7, request_options={"temperature": 1.0, "top_p": 0.9, "top_k": 3})
    if stream:
        list(adapter(http).chat_stream(call, budget(), stream_deadline=1.0))
    else:
        adapter(http).chat(call, budget())
    assert not {"temperature", "top_p", "top_k"} & set(_sent(http))


def test_top_logprobs_is_refused_before_any_io():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    for run in (lambda: adapter(http).chat(chat_call(top_logprobs=5), budget()),
                lambda: list(adapter(http).chat_stream(chat_call(top_logprobs=1), budget(), stream_deadline=1.0))):
        with pytest.raises(ProviderError) as info:
            run()
        assert info.value.kind == "unsupported" and info.value.retryable is False
    assert http.calls == []
    # zero means "not asked": it goes through
    assert adapter(http).chat(chat_call(top_logprobs=0), budget()).text == "bonjour"


def test_reply_parses_text_blocks_and_usage():
    body = json.dumps({"content": [{"type": "text", "text": "Bon"}, {"type": "text", "text": "jour"}],
                       "usage": {"input_tokens": 12, "output_tokens": 4}}).encode()
    reply = adapter(ScriptedHttp(ScriptedResponse(body=body))).chat(chat_call(), budget())
    assert (reply.text, reply.input_tokens, reply.output_tokens) == ("Bonjour", 12, 4)


def test_reply_ignores_claimed_model_name():
    reply = adapter(ScriptedHttp(ScriptedResponse(body=reply_body()))).chat(chat_call(), budget())
    assert not hasattr(reply, "model") and reply.text == "bonjour"


@pytest.mark.parametrize("content", [
    [], [{"type": "tool_use", "id": "t", "name": "f", "input": {}}],
    [{"type": "text", "text": "ok"}, {"type": "tool_use"}], [{"type": "text"}], [{"type": "text", "text": 5}],
    [{"type": "thinking", "thinking": "x"}], [{"type": "thinking", "thinking": ""}, {"type": "text", "text": ""}],
    [{"type": "redacted_thinking", "data": "x"}], ["plain"], "text", None, {"type": "text", "text": "x"},
])
def test_reply_without_text_is_invalid_response(content):
    body = json.dumps({"content": content, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
    with pytest.raises(ProviderError) as info:
        adapter(ScriptedHttp(ScriptedResponse(body=body))).chat(chat_call(), budget())
    assert info.value.kind == "invalid_response"


def test_reply_skips_thinking_blocks_and_keeps_the_text():
    # current models always think: a thinking block (empty text by default) comes before the answer
    body = json.dumps({"content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                   {"type": "redacted_thinking", "data": "x"},
                                   {"type": "text", "text": "Bon"}, {"type": "text", "text": "jour"}],
                       "usage": {"input_tokens": 2, "output_tokens": 2}}).encode()
    assert adapter(ScriptedHttp(ScriptedResponse(body=body))).chat(chat_call(), budget()).text == "Bonjour"


@pytest.mark.parametrize("body", [b"", b"not json " + BODY_MARKER.encode(), b"[]", b'{"nope": 1}'])
def test_malformed_reply_is_invalid_response(body):
    with pytest.raises(ProviderError) as info:
        adapter(ScriptedHttp(ScriptedResponse(body=body))).chat(chat_call(), budget())
    assert info.value.kind == "invalid_response" and BODY_MARKER not in str(info.value)


@pytest.mark.parametrize("usage,expected", [
    (None, (0, 0)), ({}, (0, 0)), ({"input_tokens": 0, "output_tokens": 0}, (0, 0)),
    ({"input_tokens": 5}, (5, 0)), ({"output_tokens": 9}, (0, 9)),
    ({"input_tokens": -1, "output_tokens": 1}, "bad"), ({"input_tokens": True, "output_tokens": 1}, "bad"),
    ({"input_tokens": 1, "output_tokens": "3"}, "bad"), ({"input_tokens": 1.5, "output_tokens": 1}, "bad"),
    ([1, 2], "bad"),
])
def test_usage_counts_boundaries(usage, expected):
    payload = {"content": [{"type": "text", "text": "x"}]}
    if usage is not None:
        payload["usage"] = usage
    http = ScriptedHttp(ScriptedResponse(body=json.dumps(payload).encode()))
    if expected == "bad":
        with pytest.raises(ProviderError) as info:
            adapter(http).chat(chat_call(), budget())
        assert info.value.kind == "invalid_response"
    else:
        reply = adapter(http).chat(chat_call(), budget())
        assert (reply.input_tokens, reply.output_tokens) == expected


def test_stream_text_deltas_usage_and_stop():
    response = ScriptedResponse(chunks=[
        start(11), sse({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
        PING, text_delta("Bon"), text_delta(""), text_delta("jour"),
        sse({"type": "content_block_stop", "index": 0}), usage_delta(2), STOP])
    http = ScriptedHttp(response)
    events = list(adapter(http).chat_stream(chat_call(priority="background"), budget(), stream_deadline=123.0))
    assert [e.text for e in events] == ["Bon", "jour", ""]
    assert [e.done for e in events] == [False, False, True]
    assert (events[-1].input_tokens, events[-1].output_tokens) == (11, 2)
    sent = _sent(http)
    assert sent["stream"] is True and "stream_options" not in sent
    call = http.calls[0]
    assert call["headers"]["Accept"] == "text/event-stream" and call["headers"]["x-api-key"] == KEY
    assert call["url"] == BASE + "/v1/messages" and call["headers"]["X-AFI-Priority"] == "background"
    assert response.closed and response.extensions == [123.0]


def test_stream_without_usage_reports_none_and_crlf_is_handled():
    chunks = [b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"a"}}\r\n\r\n',
              b'data: {"type":"message_stop"}\r\n\r\n']
    events = list(adapter(ScriptedHttp(ScriptedResponse(chunks=chunks))).chat_stream(
        chat_call(), budget(), stream_deadline=1.0))
    assert events[-1].done and events[-1].input_tokens is None and events[-1].output_tokens is None


@pytest.mark.parametrize("chunks", [
    [start(), text_delta("a")],  # ends without message_stop
    [],  # nothing at all
    [start(), text_delta("a"), b'data: {"type":"message_stop"'],  # the last event is cut
])
def test_stream_without_message_stop_is_invalid_response(chunks):
    response = ScriptedResponse(chunks=chunks)
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=1.0))
    assert info.value.kind == "invalid_response" and response.closed


def test_stream_extends_deadline_only_after_first_text_event():
    log: list[str] = []
    first = text_delta("Bon")
    split = len(first) - 2  # the first text event arrives in two pieces
    chunks = [start(), PING, text_delta(""), first[:split], first[split:], text_delta("jour"), STOP]
    response = ScriptedResponse(chunks=chunks, events=log)
    gen = adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=99.0)
    assert response.extensions == []  # nothing before the generator is driven
    event = next(gen)
    log.append("yielded")
    assert event.text == "Bon"
    # none after message_start, the ping, the empty delta or the incomplete event: exactly one, right
    # before the first text is yielded
    assert log == ["chunk0", "chunk1", "chunk2", "chunk3", "chunk4", "extend", "yielded"]
    rest = list(gen)
    assert response.extensions == [99.0] and rest[-1].done


def test_stream_stuck_before_text_never_extends():
    response = ScriptedResponse(chunks=[start(), PING, b'data: {"type":"content_block_delta","delta":{"ty'])
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=99.0))
    assert info.value.kind == "invalid_response"
    assert response.extensions == [] and response.closed


def thinking_block() -> list[bytes]:
    return [sse({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}}),
            sse({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": ""}}),
            sse({"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "s"}}),
            sse({"type": "content_block_stop", "index": 0})]


@pytest.mark.parametrize("chunks", [
    [start(), STOP],                                                     # nothing at all
    [start(), *thinking_block(), usage_delta(), STOP],                   # thinking only (max_tokens spent)
    [start(), sse({"type": "content_block_start", "content_block": {"type": "text", "text": ""}}),
     text_delta(""), STOP],                                              # an empty text delta is no text
])
def test_stream_without_any_text_is_invalid_response_before_yielding(chunks):
    response = ScriptedResponse(chunks=chunks)
    yielded = []
    with pytest.raises(ProviderError) as info:
        for event in adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=5.0):
            yielded.append(event)
    assert info.value.kind == "invalid_response" and yielded == []  # nothing yielded: the chain falls back
    assert response.extensions == [] and response.closed


def test_stream_skips_thinking_and_yields_the_text():
    chunks = [start(), *thinking_block(),
              sse({"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}),
              text_delta("Bon"), text_delta("jour"), usage_delta(4), STOP]
    events = list(adapter(ScriptedHttp(ScriptedResponse(chunks=chunks))).chat_stream(
        chat_call(), budget(), stream_deadline=5.0))
    assert "".join(e.text or "" for e in events) == "Bonjour" and events[-1].done


def test_stream_closes_the_response_when_abandoned():
    response = ScriptedResponse(chunks=[start(), text_delta("a"), text_delta("b"), STOP])
    gen = adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=5.0)
    assert next(gen).text == "a"
    assert not response.closed
    gen.close()
    assert response.closed


@pytest.mark.parametrize("error_type,kind,retryable", [
    ("overloaded_error", "server", True), ("api_error", "server", True),
    ("rate_limit_error", "rate_limited", True), ("authentication_error", "auth", False),
    ("invalid_request_error", "client", False), ("something_new", "invalid_response", False),
])
def test_stream_error_event_maps_kind(error_type, kind, retryable):
    event = {"type": "error", "error": {"type": error_type, "message": BODY_MARKER}}
    response = ScriptedResponse(chunks=[start(), text_delta("a"), sse(event, name="error")])
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=1.0))
    assert info.value.kind == kind and info.value.retryable is retryable
    assert BODY_MARKER not in str(info.value) and response.closed


def test_stream_error_event_without_a_readable_type_is_invalid_response():
    for event in ({"type": "error"}, {"type": "error", "error": "x"}, {"type": "error", "error": {"type": 5}}):
        with pytest.raises(ProviderError) as info:
            list(adapter(ScriptedHttp(ScriptedResponse(chunks=[sse(event)]))).chat_stream(
                chat_call(), budget(), stream_deadline=1.0))
        assert info.value.kind == "invalid_response"


@pytest.mark.parametrize("event", [
    {"type": "content_block_delta", "delta": {"type": "input_json_delta", "partial_json": "{}"}},
    {"type": "content_block_delta", "delta": {"type": "text_delta"}},
    {"type": "content_block_delta"},
    {"type": "content_block_start", "content_block": {"type": "tool_use"}},
    {"type": "message_delta", "usage": {"output_tokens": -1}},
    {"type": "message_delta", "usage": [1]},
    {"type": "message_start", "message": {"usage": {"input_tokens": "3"}}},
])
def test_stream_non_text_content_and_bad_usage_are_invalid_response(event):
    response = ScriptedResponse(chunks=[sse(event), STOP])
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=1.0))
    assert info.value.kind == "invalid_response" and response.closed


def test_stream_malformed_event_is_invalid_response_without_echo():
    bad = ScriptedResponse(chunks=[b"data: not-json " + BODY_MARKER.encode() + b"\n\n"])
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(bad)).chat_stream(chat_call(), budget(), stream_deadline=1.0))
    assert info.value.kind == "invalid_response" and BODY_MARKER not in str(info.value) and bad.closed
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(ScriptedResponse(chunks=[b"data: [1]\n\n"]))).chat_stream(
            chat_call(), budget(), stream_deadline=1.0))
    assert info.value.kind == "invalid_response"


@pytest.mark.parametrize("status,kind", STATUS_BOUNDARIES)
def test_status_boundaries(status, kind):
    chat_response = ScriptedResponse(status=status, body=reply_body())
    stream_response = ScriptedResponse(status=status, chunks=[start(), text_delta("a"), STOP])
    runs = (lambda: adapter(ScriptedHttp(chat_response)).chat(chat_call(), budget()),
            lambda: list(adapter(ScriptedHttp(stream_response)).chat_stream(
                chat_call(), budget(), stream_deadline=1.0)))
    for run, response in zip(runs, (chat_response, stream_response), strict=True):
        if kind is None:
            run()
            continue
        with pytest.raises(ProviderError) as info:
            run()
        assert (info.value.kind, info.value.status) == (kind, status)
        assert response.closed


def test_transport_errors_pass_through_and_other_exceptions_become_unexpected():
    class Raises:
        def __init__(self, exc):
            self.exc = exc

        def post(self, *args, **kwargs):
            raise self.exc

    with pytest.raises(ProviderError) as info:
        adapter(Raises(ProviderError("not_local"))).chat(chat_call(), budget())
    assert info.value.kind == "not_local"
    with pytest.raises(ProviderError) as info:
        adapter(Raises(RuntimeError(BODY_MARKER))).chat(chat_call(), budget())
    assert info.value.kind == "unexpected" and BODY_MARKER not in str(info.value)


@pytest.mark.parametrize("base,key", [
    (None, KEY), ("", KEY), ("   ", KEY), (BASE, None), (BASE, ""), (BASE, "   "), (None, None),
])
def test_unconfigured_never_calls_http(base, key):
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    a = adapter(http, key=key, base=base)
    ecall = EmbedCall(model_name="e", texts=["x"], dimensions=1, priority="live")
    for run in (lambda: a.chat(chat_call(), budget()),
                lambda: list(a.chat_stream(chat_call(), budget(), stream_deadline=1.0))):
        with pytest.raises(ProviderError) as info:
            run()
        assert info.value.kind == "not_configured"
    # embed is refused for what it is, whether or not the adapter is configured
    with pytest.raises(ProviderError) as info:
        a.embed(ecall, budget())
    assert info.value.kind == "unsupported"
    assert http.calls == []


def test_a_key_with_a_line_break_is_not_configured():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    with pytest.raises(ProviderError) as info:
        adapter(http, key="sk-fake\r\nX-Evil: 1").chat(chat_call(), budget())
    assert info.value.kind == "not_configured" and http.calls == []


def test_a_key_is_optional_when_the_provider_does_not_require_one():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    assert adapter(http, key=None, require_key=False).chat(chat_call(), budget()).text == "bonjour"
    assert "x-api-key" not in http.calls[0]["headers"]


def test_embed_refuses_without_http_call_and_never_invents_vectors():
    http = ScriptedHttp(ScriptedResponse(body=reply_body()))
    with pytest.raises(ProviderError) as info:
        adapter(http).embed(EmbedCall(model_name="e", texts=[PROMPT_MARKER], dimensions=4, priority="live"),
                            budget())
    assert info.value.kind == "unsupported" and info.value.retryable is False
    assert http.calls == []


@pytest.mark.parametrize("require_local", [True, False])
def test_require_local_is_passed_through(require_local):
    http = ScriptedHttp(ScriptedResponse(body=reply_body()),
                        ScriptedResponse(chunks=[start(), text_delta("a"), STOP]))
    a = adapter(http)
    a.chat(chat_call(require_local=require_local), budget())
    list(a.chat_stream(chat_call(require_local=require_local), budget(), stream_deadline=1.0))
    assert [c["require_local"] for c in http.calls] == [require_local, require_local]


def test_error_text_repr_and_logs_never_contain_key_body_or_prompt(caplog):
    caplog.set_level(logging.DEBUG, logger="afi")
    tainted = (BODY_MARKER + " " + KEY).encode()
    texts: list[str] = []
    cases = [
        lambda: adapter(ScriptedHttp(ScriptedResponse(status=500, body=tainted))).chat(chat_call(), budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(status=401, body=tainted))).chat(chat_call(), budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(body=tainted))).chat(chat_call(), budget()),
        lambda: list(adapter(ScriptedHttp(ScriptedResponse(chunks=[b"data: " + tainted + b"\n\n"]))).chat_stream(
            chat_call(), budget(), stream_deadline=1.0)),
        lambda: list(adapter(ScriptedHttp(ScriptedResponse(chunks=[sse({
            "type": "error", "error": {"type": "api_error", "message": BODY_MARKER + KEY}})]))).chat_stream(
            chat_call(), budget(), stream_deadline=1.0)),
        lambda: adapter(ScriptedHttp()).embed(
            EmbedCall(model_name="e", texts=[PROMPT_MARKER], dimensions=1, priority="live"), budget()),
    ]
    for run in cases:
        with pytest.raises(ProviderError) as info:
            run()
        texts += [str(info.value), repr(info.value), repr(info.value.args)]
    ok = ScriptedHttp(ScriptedResponse(body=reply_body("reply-text-marker")))
    adapter(ok).chat(chat_call(), budget())
    texts.append(repr(adapter(ok)))
    texts += [r.getMessage() for r in caplog.records] + [str(r.args) for r in caplog.records]
    assert any("provider=anthropic" in t for t in texts)  # the DEBUG line exists
    joined = "\n".join(texts)
    for secret in (KEY, BODY_MARKER, PROMPT_MARKER, "reply-text-marker", "x-api-key"):
        assert secret not in joined
    assert repr(adapter(ok)) == "AnthropicAdapter(provider='anthropic')"
