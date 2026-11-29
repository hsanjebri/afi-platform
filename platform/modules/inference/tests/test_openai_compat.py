"""The OpenAI-compatible adapter, against a stand-in for the HTTP client (no network)."""
import json
import logging
import time
from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from modules.inference.adapters.base import Budget, ChatCall, ChatMessage, EmbedCall, ProviderError
from modules.inference.adapters.openai_compat import OpenAICompatAdapter

KEY = "sk-fake-test-key-0123456789"
BODY_MARKER = "BODY-MARKER-do-not-leak"
PROMPT_MARKER = "PROMPT-MARKER-do-not-leak"


class ScriptedResponse:
    def __init__(self, status: int = 200, body: bytes = b"", chunks: list[bytes] | None = None,
                 events: list[str] | None = None):
        self.status = status
        self.content_type = "application/json"
        self._body = body
        self._chunks = chunks if chunks is not None else []
        self.events = events if events is not None else []
        self.closed = False
        self.extensions: list[float] = []

    def iter_bytes(self) -> Iterator[bytes]:
        for index, chunk in enumerate(self._chunks):
            self.events.append(f"chunk{index}")
            yield chunk

    def read(self, max_bytes: int) -> bytes:
        return self._body[:max_bytes]

    def extend_deadline(self, deadline: float) -> None:
        self.extensions.append(deadline)
        self.events.append("extend")

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> "ScriptedResponse":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class ScriptedHttp:
    def __init__(self, *responses: ScriptedResponse):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def post(self, url, headers, body, budget, *, require_local):
        self.calls.append({"url": url, "headers": headers, "body": body, "budget": budget,
                           "require_local": require_local})
        return self.responses.pop(0)


def budget() -> Budget:
    return Budget(connect_s=1.0, read_s=1.0, deadline=time.monotonic() + 30)


def chat_call(**kw) -> ChatCall:
    base = dict(model_name="model-x", messages=[ChatMessage(role="user", content=PROMPT_MARKER)],
                max_tokens=50, temperature=0.0, priority="live")
    base.update(kw)
    return ChatCall(**base)


def adapter(http, *, key: str | None = KEY, base="http://127.0.0.1:9/v1", require_key=True):
    return OpenAICompatAdapter("lunaroute", base, http, SecretStr(key) if key else None,
                               require_key=require_key)


def chat_body(text="bonjour", usage=True, **extra) -> bytes:
    payload = {"model": "claimed-other-model",
               "choices": [{"message": {"role": "assistant", "content": text}}], **extra}
    if usage:
        payload["usage"] = {"prompt_tokens": 7, "completion_tokens": 3}
    return json.dumps(payload).encode()


def sse(obj) -> bytes:
    return b"data: " + (obj if isinstance(obj, bytes) else json.dumps(obj).encode()) + b"\n\n"


def delta(text=None, role=None) -> dict:
    d = {}
    if role:
        d["role"] = role
    if text is not None:
        d["content"] = text
    return {"choices": [{"delta": d}]}


def test_chat_builds_the_request_and_parses_text_and_usage():
    http = ScriptedHttp(ScriptedResponse(body=chat_body("salut")))
    reply = adapter(http).chat(chat_call(), budget())
    call = http.calls[0]
    assert call["url"] == "http://127.0.0.1:9/v1/chat/completions"
    sent = json.loads(call["body"])
    assert sent == {"model": "model-x", "messages": [{"role": "user", "content": PROMPT_MARKER}],
                    "max_tokens": 50, "temperature": 0.0, "stream": False}
    assert (reply.text, reply.input_tokens, reply.output_tokens) == ("salut", 7, 3)
    assert reply.top_logprobs is None


def test_base_url_trailing_slash_is_normalised():
    http = ScriptedHttp(ScriptedResponse(body=chat_body()))
    adapter(http, base="http://127.0.0.1:9/v1/").chat(chat_call(), budget())
    assert http.calls[0]["url"] == "http://127.0.0.1:9/v1/chat/completions"


def test_sends_bearer_key_priority_header_and_require_local():
    http = ScriptedHttp(ScriptedResponse(body=chat_body()), ScriptedResponse(body=chat_body()))
    a = adapter(http)
    a.chat(chat_call(priority="background", require_local=False), budget())
    a.chat(chat_call(), budget())
    first, second = http.calls
    assert first["headers"]["Authorization"] == f"Bearer {KEY}"
    assert first["headers"]["X-AFI-Priority"] == "background"
    assert first["headers"]["Content-Type"] == "application/json"
    assert first["headers"]["Accept"] == "application/json"
    assert first["require_local"] is False
    assert second["require_local"] is True and second["headers"]["X-AFI-Priority"] == "live"
    # the key is in the Authorization header only
    assert KEY.encode() not in first["body"]
    assert [v for k, v in first["headers"].items() if KEY in v and k != "Authorization"] == []


def test_no_authorization_header_without_key():
    http = ScriptedHttp(ScriptedResponse(body=chat_body()))
    adapter(http, key=None, require_key=False).chat(chat_call(), budget())
    assert "Authorization" not in http.calls[0]["headers"]


def test_key_with_line_break_is_refused_without_a_call():
    http = ScriptedHttp()
    with pytest.raises(ProviderError) as info:
        adapter(http, key="abc\r\nX-Evil: 1").chat(chat_call(), budget())
    assert info.value.kind == "not_configured" and http.calls == []


def test_top_logprobs_requested_and_parsed():
    reply_body = json.dumps({
        "choices": [{"message": {"content": "B"}, "logprobs": {"content": [
            {"token": "B", "logprob": -0.1, "top_logprobs": [
                {"token": "B", "logprob": -0.1}, {"token": "A", "logprob": -2.5}]}]}}],
        "usage": {"prompt_tokens": 4, "completion_tokens": 1}}).encode()
    http = ScriptedHttp(ScriptedResponse(body=reply_body))
    reply = adapter(http).chat(chat_call(top_logprobs=5), budget())
    sent = json.loads(http.calls[0]["body"])
    assert sent["logprobs"] is True and sent["top_logprobs"] == 5
    assert reply.top_logprobs == [{"B": -0.1, "A": -2.5}]


def test_logprobs_not_requested_when_not_asked():
    http = ScriptedHttp(ScriptedResponse(body=chat_body()))
    adapter(http).chat(chat_call(), budget())
    sent = json.loads(http.calls[0]["body"])
    assert "logprobs" not in sent and "top_logprobs" not in sent


def test_reply_model_claim_is_ignored_and_bad_usage_is_a_provider_failure():
    http = ScriptedHttp(ScriptedResponse(body=chat_body(usage=False)))
    reply = adapter(http).chat(chat_call(), budget())
    assert (reply.input_tokens, reply.output_tokens) == (0, 0)  # missing usage: zero, never invented
    for bad in ({"prompt_tokens": -5, "completion_tokens": 1}, {"prompt_tokens": "9", "completion_tokens": 1},
                {"prompt_tokens": 1.5, "completion_tokens": 1}, {"prompt_tokens": True, "completion_tokens": 1},
                [1, 2]):
        body = json.dumps({"choices": [{"message": {"content": "x"}}], "usage": bad}).encode()
        with pytest.raises(ProviderError) as info:
            adapter(ScriptedHttp(ScriptedResponse(body=body))).chat(chat_call(), budget())
        assert info.value.kind == "invalid_response"


def test_empty_chat_reply_is_invalid_response():
    with pytest.raises(ProviderError) as info:
        adapter(ScriptedHttp(ScriptedResponse(body=chat_body("")))).chat(chat_call(), budget())
    assert info.value.kind == "invalid_response"


def test_one_character_chat_reply_succeeds():
    reply = adapter(ScriptedHttp(ScriptedResponse(body=chat_body("x")))).chat(chat_call(), budget())
    assert reply.text == "x"


def test_stream_yields_deltas_then_usage():
    chunks = [
              sse(delta(role="assistant")), sse(delta("Bon")), sse(delta("jour")),
              sse({"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 2}}),
              b"data: [DONE]\n\n"]
    response = ScriptedResponse(chunks=chunks)
    http = ScriptedHttp(response)
    events = list(adapter(http).chat_stream(chat_call(), budget(), stream_deadline=123.0))
    assert [e.text for e in events] == ["Bon", "jour", ""]
    assert [e.done for e in events] == [False, False, True]
    assert (events[-1].input_tokens, events[-1].output_tokens) == (11, 2)
    sent = json.loads(http.calls[0]["body"])
    assert sent["stream"] is True and sent["stream_options"] == {"include_usage": True}
    assert http.calls[0]["headers"]["Accept"] == "text/event-stream"
    assert response.closed and response.extensions == [123.0]


def test_stream_without_usage_reports_none_and_crlf_is_handled():
    chunks = [b'data: {"choices":[{"delta":{"content":"a"}}]}\r\n\r\n', b"data: [DONE]\r\n\r\n"]
    events = list(adapter(ScriptedHttp(ScriptedResponse(chunks=chunks))).chat_stream(
        chat_call(), budget(), stream_deadline=1.0))
    assert events[-1].done and events[-1].input_tokens is None and events[-1].output_tokens is None


def test_stream_extends_the_deadline_only_after_the_first_text_event():
    log: list[str] = []
    text_event = sse(delta("Bon"))
    split = len(text_event) - 2  # the first text event arrives in two pieces
    chunks = [sse(delta(role="assistant")), sse(delta("")), text_event[:split], text_event[split:],
              sse(delta("jour")), b"data: [DONE]\n\n"]
    response = ScriptedResponse(chunks=chunks, events=log)
    gen = adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=99.0)
    assert response.extensions == []  # nothing before the generator is driven
    first = next(gen)
    log.append("yielded")
    assert first.text == "Bon"
    # no extension after the head, after the role-only event, after the empty event, nor after
    # the incomplete first event: exactly one, right before the text event is yielded
    assert log == ["chunk0", "chunk1", "chunk2", "chunk3", "extend", "yielded"]
    assert response.extensions == [99.0]
    rest = list(gen)
    assert response.extensions == [99.0] and rest[-1].done


def test_stream_stuck_on_an_incomplete_first_event_never_extends():
    response = ScriptedResponse(chunks=[sse(delta(role="assistant")), b'data: {"choices":[{"delta":{"con'])
    gen = adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=99.0)
    with pytest.raises(ProviderError) as info:  # the stream ends without [DONE]
        list(gen)
    assert info.value.kind == "invalid_response"
    assert response.extensions == [] and response.closed


def test_stream_with_only_done_is_invalid_response():
    response = ScriptedResponse(chunks=[b"data: [DONE]\n\n"])
    gen = adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=5.0)
    with pytest.raises(ProviderError) as info:
        next(gen)
    assert info.value.kind == "invalid_response"
    assert response.closed and response.extensions == []


@pytest.mark.parametrize("event", [
    {"choices": []},                                                  # no choices at all
    {"choices": [{"delta": {"reasoning_content": "x"}}]},             # reasoning only
    {"choices": [{"delta": {"content": ""}}]},                        # empty content
    {"choices": [{"delta": {"role": "assistant"}}]},                  # role only
])
def test_stream_without_any_text_is_invalid_response(event):
    response = ScriptedResponse(chunks=[sse(event), b"data: [DONE]\n\n"])
    gen = adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=5.0)
    with pytest.raises(ProviderError) as info:
        next(gen)
    assert info.value.kind == "invalid_response"
    assert response.closed and response.extensions == []


def test_stream_with_one_character_of_text_succeeds():
    response = ScriptedResponse(chunks=[sse(delta("x")), b"data: [DONE]\n\n"])
    events = list(adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=5.0))
    assert [e.text for e in events] == ["x", ""] and events[-1].done
    assert response.extensions == [5.0]


def test_empty_content_delta_before_real_text_is_not_a_failure():
    chunks = [sse(delta("")), sse(delta("Bon")), b"data: [DONE]\n\n"]
    response = ScriptedResponse(chunks=chunks)
    events = list(adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=5.0))
    assert [e.text for e in events] == ["Bon", ""] and events[-1].done
    assert response.extensions == [5.0]


def test_usage_only_chunk_after_text_is_not_a_failure():
    chunks = [sse(delta("a")), sse({"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 1}}),
              b"data: [DONE]\n\n"]
    events = list(adapter(ScriptedHttp(ScriptedResponse(chunks=chunks))).chat_stream(
        chat_call(), budget(), stream_deadline=5.0))
    assert [e.text for e in events] == ["a", ""] and events[-1].done
    assert (events[-1].input_tokens, events[-1].output_tokens) == (4, 1)


def test_stream_closes_the_response_when_abandoned():
    response = ScriptedResponse(chunks=[sse(delta("a")), sse(delta("b")), b"data: [DONE]\n\n"])
    gen = adapter(ScriptedHttp(response)).chat_stream(chat_call(), budget(), stream_deadline=5.0)
    assert next(gen).text == "a"
    assert not response.closed
    gen.close()
    assert response.closed


def test_stream_error_status_and_malformed_event():
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(ScriptedResponse(status=503))).chat_stream(
            chat_call(), budget(), stream_deadline=1.0))
    assert (info.value.kind, info.value.status) == ("server", 503)
    bad = ScriptedResponse(chunks=[b"data: not-json " + BODY_MARKER.encode() + b"\n\n"])
    with pytest.raises(ProviderError) as info:
        list(adapter(ScriptedHttp(bad)).chat_stream(chat_call(), budget(), stream_deadline=1.0))
    assert info.value.kind == "invalid_response" and BODY_MARKER not in str(info.value)
    assert bad.closed


def test_embed_orders_by_index_and_checks_dimensions():
    def body(items, usage=True):
        payload = {"data": items}
        if usage:
            payload["usage"] = {"prompt_tokens": 6}
        return json.dumps(payload).encode()

    call = EmbedCall(model_name="emb", texts=["a", "b"], dimensions=2, priority="background")
    http = ScriptedHttp(ScriptedResponse(body=body([
        {"index": 1, "embedding": [3, 4]}, {"index": 0, "embedding": [1.5, 2]}])))
    reply = adapter(http).embed(call, budget())
    assert reply.vectors == [[1.5, 2.0], [3.0, 4.0]] and reply.input_tokens == 6
    assert http.calls[0]["url"].endswith("/embeddings")
    assert json.loads(http.calls[0]["body"]) == {"model": "emb", "input": ["a", "b"]}
    bad_items = [
        [{"index": 0, "embedding": [1, 2]}],                                     # count
        [{"index": 0, "embedding": [1, 2]}, {"index": 0, "embedding": [1, 2]}],  # duplicate index
        [{"index": 0, "embedding": [1, 2]}, {"index": 2, "embedding": [1, 2]}],  # index out of range
        [{"index": 0, "embedding": [1, 2]}, {"index": 1, "embedding": [1, 2, 3]}],  # dimensions
        [{"index": 0, "embedding": [1, 2]}, {"index": 1, "embedding": [1, "x"]}],  # not a number
        [{"index": 0, "embedding": [1, 2]}, {"index": 1, "embedding": [1, None]}],
        [{"index": 0, "embedding": [1, 2]}, {"index": 1, "embedding": [True, 1]}],
        [{"index": 0, "embedding": [1, 2]}, {"index": 1}],
    ]
    for items in bad_items:
        with pytest.raises(ProviderError) as info:
            adapter(ScriptedHttp(ScriptedResponse(body=body(items)))).embed(call, budget())
        assert info.value.kind == "invalid_response"
    for nonfinite in (b"NaN", b"Infinity"):  # Python's json accepts these literals
        raw = b'{"data":[{"index":0,"embedding":[1,2]},{"index":1,"embedding":[1,' + nonfinite + b"]}]}"
        with pytest.raises(ProviderError) as info:
            adapter(ScriptedHttp(ScriptedResponse(body=raw))).embed(call, budget())
        assert info.value.kind == "invalid_response"


@pytest.mark.parametrize("status,kind", [
    (301, "client"), (307, "client"), (400, "client"), (401, "auth"), (403, "auth"),
    (408, "timeout"), (429, "rate_limited"), (500, "server"), (503, "server")])
def test_status_codes_map_to_error_kinds(status, kind):
    response = ScriptedResponse(status=status, body=BODY_MARKER.encode())
    with pytest.raises(ProviderError) as info:
        adapter(ScriptedHttp(response)).chat(chat_call(), budget())
    assert (info.value.kind, info.value.status) == (kind, status)
    assert response.closed
    assert info.value.retryable == (kind in {"timeout", "rate_limited", "server"})


@pytest.mark.parametrize("body", [
    b"", b"not json", b"[]", b"null", b"{}", b'{"choices": []}', b'{"choices": [1]}',
    b'{"choices": [{}]}', b'{"choices": [{"message": {}}]}',
    b'{"choices": [{"message": {"content": null}}]}',
    b'{"choices": [{"message": {"content": 5}}]}', b"\xff\xfe",
    b'{"choices": [{"message": {"content": "x"}, "logprobs": {"content": "no"}}]}',
])
def test_malformed_json_and_missing_fields_are_invalid_response(body):
    with pytest.raises(ProviderError) as info:
        adapter(ScriptedHttp(ScriptedResponse(body=body))).chat(chat_call(top_logprobs=3), budget())
    assert info.value.kind == "invalid_response" and not info.value.retryable


def test_unconfigured_adapter_never_calls_http():
    call, ecall = chat_call(), EmbedCall(model_name="e", texts=["a"], dimensions=1, priority="live")
    for a in (adapter(ScriptedHttp(), base=None), adapter(ScriptedHttp(), base=""),
              adapter(ScriptedHttp(), key=None), adapter(ScriptedHttp(), key="   ")):
        for run in (lambda: a.chat(call, budget()),
                    lambda: list(a.chat_stream(call, budget(), stream_deadline=1.0)),
                    lambda: a.embed(ecall, budget())):
            with pytest.raises(ProviderError) as info:
                run()
            assert info.value.kind == "not_configured"
        assert a._http.calls == []
    # a key is optional when the provider does not require one
    http = ScriptedHttp(ScriptedResponse(body=chat_body()))
    assert adapter(http, key=None, require_key=False).chat(call, budget()).text == "bonjour"


def test_error_text_and_logs_never_contain_key_or_body(caplog):
    caplog.set_level(logging.DEBUG, logger="afi")
    tainted = (BODY_MARKER + " " + KEY).encode()
    texts: list[str] = []
    cases = [
        lambda: adapter(ScriptedHttp(ScriptedResponse(status=500, body=tainted))).chat(chat_call(), budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(status=401, body=tainted))).chat(chat_call(), budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(body=tainted))).chat(chat_call(), budget()),
        lambda: list(adapter(ScriptedHttp(ScriptedResponse(chunks=[b"data: " + tainted + b"\n\n"]))).chat_stream(
            chat_call(), budget(), stream_deadline=1.0)),
        lambda: adapter(ScriptedHttp(ScriptedResponse(body=tainted))).embed(
            EmbedCall(model_name="e", texts=[PROMPT_MARKER], dimensions=1, priority="live"), budget()),
    ]
    for run in cases:
        with pytest.raises(ProviderError) as info:
            run()
        texts += [str(info.value), repr(info.value), repr(info.value.args)]
    ok = ScriptedHttp(ScriptedResponse(body=chat_body("reply-text-marker")))
    adapter(ok).chat(chat_call(), budget())
    texts.append(repr(adapter(ok)))
    texts += [r.getMessage() for r in caplog.records] + [str(r.args) for r in caplog.records]
    assert any("provider=lunaroute" in t for t in texts)  # the DEBUG line exists
    joined = "\n".join(texts)
    for secret in (KEY, BODY_MARKER, PROMPT_MARKER, "reply-text-marker", "Bearer"):
        assert secret not in joined


def _sent(http) -> dict:
    return json.loads(http.calls[0]["body"])


def test_chat_request_options_reach_the_body():
    http = ScriptedHttp(ScriptedResponse(body=chat_body()))
    adapter(http).chat(chat_call(request_options={"reasoning_effort": "none"}), budget())
    assert _sent(http)["reasoning_effort"] == "none"


def test_chat_request_options_cannot_override_reserved_fields():
    http = ScriptedHttp(ScriptedResponse(body=chat_body()))
    hostile = {"model": "evil", "messages": [], "max_tokens": 9999, "logprobs": True, "stream": True,
               "temperature": 2.0, "top_logprobs": 7, "reasoning_effort": "none"}
    adapter(http).chat(chat_call(request_options=hostile), budget())
    sent = _sent(http)
    assert sent["model"] == "model-x" and sent["max_tokens"] == 50 and sent["stream"] is False
    assert sent["messages"][0]["content"] == PROMPT_MARKER and sent["temperature"] == 0.0
    assert "logprobs" not in sent and "top_logprobs" not in sent
    assert sent["reasoning_effort"] == "none"


def test_chat_without_request_options_sends_exactly_the_same_body():
    http = ScriptedHttp(ScriptedResponse(body=chat_body()))
    adapter(http).chat(chat_call(), budget())
    assert _sent(http) == {"model": "model-x", "messages": [{"role": "user", "content": PROMPT_MARKER}],
                           "max_tokens": 50, "temperature": 0.0, "stream": False}


def test_stream_request_options_reach_the_body_without_overriding():
    events = [b'data: {"choices": [{"delta": {"content": "a"}}]}\n\n', b"data: [DONE]\n\n"]
    http = ScriptedHttp(ScriptedResponse(chunks=events))
    call = chat_call(request_options={"reasoning_effort": "none", "stream": False, "stream_options": {}})
    list(adapter(http).chat_stream(call, budget(), stream_deadline=time.monotonic() + 30))
    sent = _sent(http)
    assert sent["reasoning_effort"] == "none" and sent["stream"] is True
    assert sent["stream_options"] == {"include_usage": True}
