import json
import socket
import time

import pytest

from modules.inference.adapters.base import Budget, ChatCall, ChatMessage, EmbedCall, ProviderError
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.decisions import choose, from_logprobs, from_verbalized, instruction, labels


def _budget() -> Budget:
    return Budget(connect_s=1.0, read_s=1.0, deadline=time.monotonic() + 5)


def _call(text="hello", model="m1", **kw) -> ChatCall:
    return ChatCall(model_name=model, messages=[ChatMessage(role="user", content=text)], max_tokens=16,
                    temperature=0.0, priority="live", **kw)


@pytest.mark.parametrize("n", [2, 26])
def test_fake_adapter_reads_bracketed_option_lines(n):
    options = [f"Option{i}" for i in range(n)]
    call = _call(instruction(options, "verbalized"))
    reply = FakeAdapter().chat(call, _budget())
    dist = json.loads(reply.text)
    assert list(dist) == labels(n)
    assert abs(sum(dist.values()) - 1.0) < 1e-4
    lp = FakeAdapter().chat(_call(instruction(options, "logprobs"), top_logprobs=5), _budget())
    assert set(lp.top_logprobs[0]) == set(labels(n))


def test_ok_is_deterministic():
    a, b = FakeAdapter(), FakeAdapter()
    assert a.chat(_call(), _budget()).text == b.chat(_call(), _budget()).text
    assert a.chat(_call("x"), _budget()).text != a.chat(_call("y"), _budget()).text
    options = ["oui", "non", "peut-etre"]
    lbls = labels(3)
    decide = _call(instruction(options, "verbalized"))
    reply = a.chat(decide, _budget())
    assert reply == b.chat(decide, _budget())
    dist = from_verbalized(reply.text, lbls, options)
    assert choose(dist, lbls, options)[0] in options
    lp = a.chat(_call(instruction(options, "logprobs"), top_logprobs=3), _budget())
    assert lp.top_logprobs is not None and len(lp.top_logprobs) == 1
    choose(from_logprobs(lp.top_logprobs[0], lbls), lbls, options)
    assert [e.text for e in a.chat_stream(_call(), _budget(), stream_deadline=0.0)][:3] != []


def test_stream_yields_three_text_parts_then_done():
    events = list(FakeAdapter().chat_stream(_call(), _budget(), stream_deadline=time.monotonic() + 9))
    assert [e.done for e in events] == [False, False, False, True]
    assert "".join(e.text for e in events) == FakeAdapter().chat(_call(), _budget()).text


def test_script_is_consumed_in_order_then_repeats():
    fake = FakeAdapter({"m1": ["reply:one", "fail:server", "reply:last"]})
    assert fake.chat(_call(), _budget()).text == "one"
    with pytest.raises(ProviderError):
        fake.chat(_call(), _budget())
    assert fake.chat(_call(), _budget()).text == "last"
    assert fake.chat(_call(), _budget()).text == "last"
    assert fake.chat(_call(model="other"), _budget()).text.startswith("fake-")


@pytest.mark.parametrize("kind,retryable", [("server", True), ("auth", False), ("timeout", True), ("tls", False)])
def test_fail_raises_provider_error_of_that_kind(kind, retryable):
    fake = FakeAdapter({"m1": [f"fail:{kind}"]})
    with pytest.raises(ProviderError) as info:
        fake.chat(_call(), _budget())
    assert info.value.kind == kind and info.value.retryable is retryable
    with pytest.raises(ProviderError):
        fake.embed(EmbedCall(model_name="m1", texts=["a"], dimensions=4, priority="live"), _budget())


def test_embed_has_requested_dimensions():
    fake = FakeAdapter()
    reply = fake.embed(EmbedCall(model_name="e", texts=["a", "b"], dimensions=100, priority="background"), _budget())
    assert len(reply.vectors) == 2 and all(len(v) == 100 for v in reply.vectors)
    assert reply.vectors[0] != reply.vectors[1]
    assert reply == FakeAdapter().embed(
        EmbedCall(model_name="e", texts=["a", "b"], dimensions=100, priority="background"), _budget())


def test_calls_are_recorded():
    fake = FakeAdapter()
    budget = _budget()
    fake.chat(_call(require_local=False), budget)
    fake.embed(EmbedCall(model_name="e", texts=["a"], dimensions=2, priority="live"), budget)
    list(fake.chat_stream(_call(), budget, stream_deadline=0.0))
    assert fake.calls == [("chat", "m1", budget, False), ("embed", "e", budget, True),
                          ("chat_stream", "m1", budget, True)]


def test_unknown_script_entry_is_rejected_without_quoting_it():
    with pytest.raises(ValueError) as info:
        FakeAdapter({"m1": ["boom-secret"]}).chat(_call(), _budget())
    assert "boom-secret" not in str(info.value)


def test_fake_opens_no_socket(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("socket used")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    fake = FakeAdapter()
    fake.chat(_call(), _budget())
    list(fake.chat_stream(_call(), _budget(), stream_deadline=0.0))
    fake.embed(EmbedCall(model_name="e", texts=["a"], dimensions=3, priority="live"), _budget())
    json.dumps(fake.calls[0][0])


def test_call_with_abort_set_is_preempted_and_unset_abort_is_ignored():
    import threading

    from modules.inference.adapters.base import Budget, ChatCall, ChatMessage, ProviderError
    from modules.inference.adapters.fake import FakeAdapter

    call = ChatCall(model_name="m", messages=[ChatMessage(role="user", content="x")], max_tokens=5,
                    temperature=0.0, priority="background")
    abort = threading.Event()
    adapter = FakeAdapter()
    assert adapter.chat(call, Budget(1, 1, 10**12, abort)).text.startswith("fake-")
    abort.set()
    try:
        adapter.chat(call, Budget(1, 1, 10**12, abort))
    except ProviderError as exc:
        assert exc.kind == "preempted"
    else:
        raise AssertionError("expected preempted")
    assert FakeAdapter.supports_abort is True
