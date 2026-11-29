"""End-to-end guarantees over real local sockets: the contract functions, the real adapters and HTTP
client, fake servers on 127.0.0.1. Needs neither PostgreSQL nor Redis. Fake values only."""
import json
import logging
import threading
import time
import traceback

import pytest
import yaml
from pydantic import ValidationError

from modules.inference.cache import BoundedCache, MemoryCache
from modules.inference.contract import (
    DecideRequest,
    EmbedRequest,
    GenerateRequest,
    NoModelAvailable,
    OperationMismatch,
    PolicyBlocked,
    StreamInterrupted,
    UnknownTask,
    decide,
    embed,
    generate,
    stream,
)
from modules.inference.meter import AsyncMeter, SqlSink
from modules.inference.runtime import shutdown, use_runtime
from modules.inference.registry import REGISTRY_FILE
from modules.inference.tests.anthropic_fixtures import anthropic_handler
from modules.inference.tests.fake_http_server import (
    Close,
    FakeHTTPServer,
    Hang,
    Raw,
    Respond,
    Sse,
    SseTrickle,
    TrickleBody,
    TrickleHeaders,
)
from modules.inference.tests.helpers import http_model, write_registry
from modules.inference.tests.netaudit import NetworkAudit
from modules.inference.tests.openai_fixtures import (
    BUDGETS,
    FAKE_KEY,
    VECTOR_VALUE,
    build_runtime,
    openai_handler,
    resolver_to,
    write_standard_registry,
)
from modules.inference.tests.tls_certs import make_cert

BOUND = BUDGETS["call_s"] + 1.0
OK = openai_handler({"*": "ok"})
PUBLIC = [{"role": "user", "content": "question publique", "level": "public"}]
OPTIONS = ["alpha-option", "beta-option"]


class World:
    """Servers and runtimes of one test, all shut down at the end."""

    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.servers: list[FakeHTTPServer] = []
        self.runtimes = []

    def server(self, handler=OK, **kwargs) -> FakeHTTPServer:
        server = FakeHTTPServer(handler, **kwargs)
        self.servers.append(server)
        return server

    def dead_url(self) -> str:
        """The URL of a port nothing listens on any more."""
        server = FakeHTTPServer(OK)
        server.stop()
        return server.url

    def runtime(self, servers, *, registry=None, **kwargs):
        path = registry or write_standard_registry(self.tmp_path)
        rt = build_runtime(path, servers, **kwargs)
        self.runtimes.append(rt)
        return rt

    def rows(self, rt):
        rt.meter.flush(5.0)
        return rt.meter._sink.rows

    def close(self) -> None:
        for rt in self.runtimes:
            shutdown(rt)
        for server in self.servers:
            server.stop()


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def gen(task="proc.gen", level="public", text="question publique", **kw) -> GenerateRequest:
    return GenerateRequest(task=task, messages=[{"role": "user", "content": text, "level": level}], **kw)


def pick(task="proc.pick", options_level="public", options=OPTIONS) -> DecideRequest:
    return DecideRequest(task=task, messages=PUBLIC, options=options, options_level=options_level)


def embedding(task="proc.emb", level="public") -> EmbedRequest:
    return EmbedRequest(task=task, texts=["un texte"], level=level)


def connects(audit: NetworkAudit):
    return [e for e in audit.events if e.event in ("socket.connect", "socket.connect_ex")]


# -- G1 ---------------------------------------------------------------------------------------------


class RecordingCache:
    """Not a NullCache, so the service would use it if it got that far."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, key, *, limit_s):
        self.calls.append("get")

    def set(self, key, value, ttl_s, *, limit_s):
        self.calls.append("set")


def test_refusal_path_is_free_of_network_io(world):
    luna, olla = world.server(), world.server()
    cache = RecordingCache()
    resolutions: list[str] = []

    def spy(host, port, *args, **kwargs):
        resolutions.append(host)
        return resolver_to("127.0.0.1")(host, port)

    rt = world.runtime({"lunaroute": luna, "ollama": olla}, cache=cache, resolver=spy)
    refused = [
        (PolicyBlocked, lambda: generate(gen("proc.only_luna", level="confidential"))),
        (PolicyBlocked, lambda: generate(gen("proc.only_luna", level=None))),
        (PolicyBlocked, lambda: generate(gen("proc.only_luna", level="personal"))),
        (PolicyBlocked, lambda: decide(pick("proc.pick_luna", options_level=None))),
        (PolicyBlocked, lambda: embed(embedding("proc.emb_luna", level=None))),
        (UnknownTask, lambda: generate(gen("proc.nope"))),
        (OperationMismatch, lambda: embed(embedding("proc.gen"))),
        (OperationMismatch, lambda: generate(gen("proc.pick"))),
    ]
    started = time.monotonic()
    with use_runtime(rt), NetworkAudit() as audit:
        for expected, call in refused:
            with pytest.raises(expected):
                call()
        with pytest.raises(PolicyBlocked):
            stream(gen("proc.stream_luna", level="confidential"))
    assert time.monotonic() - started < 1.0
    assert audit.on_thread(threading.get_ident()) == []
    assert connects(audit) == []  # from any thread, to any address
    assert audit.connects_to(luna.port) == [] and audit.connects_to(olla.port) == []
    assert resolutions == []
    assert luna.request_count() == 0 and olla.request_count() == 0
    assert cache.calls == []
    rows = world.rows(rt)
    assert [r.outcome for r in rows] == ["blocked"] * 6  # UnknownTask and OperationMismatch write no row
    assert all(r.attempt == 0 and r.provider is None and r.model is None for r in rows)


def test_unconfigured_provider_makes_no_network_request(world):
    resolutions: list[str] = []

    def spy(host, port, *args, **kwargs):
        resolutions.append(host)
        return resolver_to("127.0.0.1")(host, port)

    # no URL at all
    rt = world.runtime({}, resolver=spy)
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_luna"))
    assert audit.events == [] and resolutions == []
    assert [r.error_kind for r in world.rows(rt) if r.outcome == "failed"] == ["not_configured"]

    # a URL but no key
    server = world.server()
    rt = world.runtime({"lunaroute": server}, api_key=None, resolver=spy)
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_luna"))
    assert audit.events == [] and resolutions == [] and server.request_count() == 0
    assert [r.error_kind for r in world.rows(rt) if r.outcome == "failed"] == ["not_configured"]


@pytest.mark.parametrize("task,provider", [("proc.only_anthropic", "anthropic"), ("proc.only_openai", "openai")])
@pytest.mark.parametrize("shape", ["no_url_no_key", "key_without_url", "url_without_key"])
def test_unconfigured_fallback_provider_makes_no_network_request(world, task, provider, shape):
    server = world.server(anthropic_handler({}) if provider == "anthropic" else OK)
    servers = {} if shape in ("no_url_no_key", "key_without_url") else {provider: server}
    rt = world.runtime(servers, api_key=None if shape != "key_without_url" else FAKE_KEY, real_adapters=True)
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):
            generate(gen(task))
    assert audit.events == []  # no name resolved, no socket opened
    assert server.request_count() == 0
    assert [r.error_kind for r in world.rows(rt) if r.outcome == "failed"] == ["not_configured"]


def test_confidential_call_on_anthropic_is_blocked_before_any_request(world):
    claude = world.server(anthropic_handler({}))
    rt = world.runtime({"anthropic": claude}, real_adapters=True)
    with use_runtime(rt), NetworkAudit() as audit:
        for level in ("confidential", "personal", None):
            with pytest.raises(PolicyBlocked):
                generate(gen("proc.only_anthropic", level=level))
        with pytest.raises(PolicyBlocked):
            list(stream(gen("proc.stream_anthropic", level="confidential")))
    assert claude.request_count() == 0 and audit.connects_to(claude.port) == []
    assert connects(audit) == []
    assert [r.outcome for r in world.rows(rt)] == ["blocked"] * 4
    # control: a public call goes through the same runtime to the same server
    with use_runtime(rt):
        assert generate(gen("proc.only_anthropic")).usage.model == "anthropic.chat"
    assert claude.request_count() == 1


def test_confidential_call_on_openai_is_blocked_before_any_request(world):
    server = world.server()
    rt = world.runtime({"openai": server.url + "/v1"}, real_adapters=True)
    with use_runtime(rt), NetworkAudit() as audit:
        for level in ("confidential", "personal", None):
            with pytest.raises(PolicyBlocked):
                generate(gen("proc.only_openai", level=level))
    assert server.request_count() == 0 and connects(audit) == []


# -- G2 ---------------------------------------------------------------------------------------------


def test_remote_ollama_never_receives_confidential_data(world):
    luna, olla = world.server(), world.server()
    # a name outside the allow-list: its clearance is capped at internal whatever the registry declares
    rt = world.runtime({"lunaroute": luna, "ollama": f"http://ollama.example.test:{olla.port}"})
    with use_runtime(rt), NetworkAudit() as audit:
        for task in ("proc.only_ollama", "proc.gen"):
            for level in ("confidential", None):
                with pytest.raises(PolicyBlocked):
                    generate(gen(task, level=level))
    assert connects(audit) == []
    assert luna.request_count() == 0 and olla.request_count() == 0
    # control: a public call is served (the plumbing works), by the internal-cleared primary
    with use_runtime(rt):
        assert generate(gen()).usage.model == "lunaroute.chat"
    assert luna.request_count() == 1 and olla.request_count() == 0


def test_allow_listed_name_resolving_to_a_public_address_is_refused(world):
    olla = world.server()
    name = "ollama.afi.test"
    rt = world.runtime({"ollama": f"https://{name}:{olla.port}"}, local_hosts=name,
                       resolver=resolver_to("8.8.8.8"))
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):  # the gate admits it by configuration; the client refuses it
            generate(gen("proc.only_ollama", level="confidential"))
    assert connects(audit) == [] and olla.request_count() == 0
    assert [r.error_kind for r in world.rows(rt) if r.outcome == "failed"] == ["not_local"]
    # control: the same name resolving to loopback is connected to (the TLS handshake then fails)
    rt = world.runtime({"ollama": f"https://{name}:{olla.port}"}, local_hosts=name,
                       resolver=resolver_to("127.0.0.1"))
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_ollama", level="confidential"))
    assert audit.connects_to(olla.port) != []


def test_http_localhost_resolving_to_a_remote_address_sends_nothing(world):
    server = world.server()
    url = f"http://localhost:{server.port}"
    rt = world.runtime({"lunaroute": url}, resolver=resolver_to("203.0.113.9"))
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_luna"))  # a public call: plain http still goes only to loopback
    assert connects(audit) == [] and audit.connects_to(server.port) == []
    assert server.request_count() == 0  # so the key was not sent either
    assert [r.error_kind for r in world.rows(rt) if r.outcome == "failed"] == ["not_local"]
    # with a fallback the fallback serves
    olla = world.server()
    rt = world.runtime({"lunaroute": url, "ollama": olla}, resolver=_localhost_is_remote)
    with use_runtime(rt):
        result = generate(gen())
    assert result.usage.fallback_used and server.request_count() == 0
    # the same name resolving to loopback works, and the key is sent to that server only
    rt = world.runtime({"lunaroute": url}, resolver=resolver_to("127.0.0.1"))
    with use_runtime(rt):
        assert generate(gen("proc.only_luna")).text == "ok-reply"
    assert server.request_count() == 1
    assert server.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_redirect_is_never_followed(world):
    target = world.server()
    redirecting = world.server(Respond(status=307, headers=(("Location", f"{target.url}/v1/chat/completions"),)))
    rt = world.runtime({"lunaroute": redirecting})
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_luna"))
    assert redirecting.request_count() == 1 and target.request_count() == 0
    assert [r.error_kind for r in world.rows(rt) if r.outcome == "failed"] == ["client"]


# -- G4 ---------------------------------------------------------------------------------------------


def _plain(behaviour):
    def build(world):
        return world.server(openai_handler({"*": behaviour})), None, True

    return build


def _refused(world):
    return world.dead_url(), None, False


def _localhost_is_remote(host, port, *args, **kwargs):
    """`localhost` resolves to a public address; any other name (here a literal) to loopback."""
    return resolver_to("203.0.113.9" if host == "localhost" else "127.0.0.1")(host, port)


def _not_local(world):
    server = world.server()
    return f"http://localhost:{server.port}", _localhost_is_remote, False


def _tls(world):
    cert = make_cert(world.tmp_path, ips=("127.0.0.1",))  # self-signed, so untrusted
    return world.server(tls=cert), None, False


FAILURES = {
    "500": _plain(Respond(status=500)),
    "503": _plain(Respond(status=503)),
    "429": _plain(Respond(status=429)),
    "401": _plain(Respond(status=401)),
    "non-json": _plain(Respond(body=b"this is not json")),
    "close": _plain(Close()),
    "hang": _plain(Hang()),
    "trickle-headers": _plain(TrickleHeaders()),
    "trickle-body": _plain(TrickleBody()),
    "refused": _refused,
    "not-local": _not_local,
    "tls": _tls,
}


@pytest.mark.parametrize("name", list(FAILURES))
def test_provider_failure_falls_back_without_error(world, name):
    built = FAILURES[name](world)
    primary, resolver = built[0], built[1]
    olla = world.server()
    rt = world.runtime({"lunaroute": primary, "ollama": olla}, resolver=resolver)
    started = time.monotonic()
    with use_runtime(rt):
        result = generate(gen())
    assert time.monotonic() - started < BOUND
    assert result.text == "ok-reply"
    assert result.usage.fallback_used is True and result.usage.model == "ollama.chat"
    assert olla.request_count() == 1
    if hasattr(primary, "request_count"):
        assert primary.request_count() == (1 if built[2] else 0)


def test_invalid_decision_and_wrong_embedding_size_fall_back(world):
    luna = world.server(openai_handler({"luna-chat": "reply:maybe", "luna-embed": "wrong_dims"}))
    olla = world.server()
    rt = world.runtime({"lunaroute": luna, "ollama": olla})
    with use_runtime(rt):
        decision = decide(pick())
        vectors = embed(embedding())
    assert decision.usage.fallback_used and decision.usage.model == "ollama.chat"
    assert decision.choice == "alpha-option" and abs(sum(decision.probabilities.values()) - 1) < 1e-9
    assert vectors.usage.fallback_used and vectors.usage.model == "ollama.embed"
    assert luna.request_count() == 2  # the primary really answered, wrongly


def test_decide_logprobs_and_verbalized_paths_over_http(world):
    luna = world.server(openai_handler({"luna-chat": 'logprobs:{"A": -2.0, "B": -0.1}'}))
    rt = world.runtime({"lunaroute": luna, "ollama": world.server()})
    with use_runtime(rt):
        result = decide(pick())
    assert result.method == "logprobs" and result.choice == "beta-option"
    assert set(result.probabilities) == set(OPTIONS) and abs(sum(result.probabilities.values()) - 1) < 1e-9
    assert luna.requests[0].json["logprobs"] is True and luna.requests[0].json["top_logprobs"] == 2


def test_verbalized_decide_on_lunaroute_parses_a_reply_starting_with_think_close(world):
    from modules.inference.registry import REGISTRY_FILE, load_registry

    shipped = load_registry(REGISTRY_FILE, allow_fake=False)._models["lunaroute.chat"]
    assert shipped.decide_mode == "verbalized"
    models = [http_model("lunaroute.chat", name="luna-chat", decide_mode=shipped.decide_mode,
                         request_options=dict(shipped.request_options))]
    path = write_registry(world.tmp_path, models, [
        {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "lunaroute.chat"}])
    luna = world.server(openai_handler({"luna-chat": 'reply:</think>{"A": 0.2, "B": 0.8}'}))
    rt = world.runtime({"lunaroute": luna}, registry=path)
    with use_runtime(rt):
        result = decide(pick())
    assert result.method == "verbalized" and result.choice == "beta-option"
    sent = luna.requests[0].json
    assert "logprobs" not in sent and sent["reasoning_effort"] == "none"


def test_every_eligible_model_failing_raises_no_model_available(world):
    rt = world.runtime({"lunaroute": world.server(Respond(status=500)), "ollama": world.server(Respond(status=401))})
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable):
            generate(gen())


# -- G7 ---------------------------------------------------------------------------------------------


def _bounded_failure(world, behaviour):
    server = world.server(behaviour)
    rt = world.runtime({"lunaroute": server})
    started = time.monotonic()
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable) as caught:
            generate(gen("proc.only_luna"))
    assert time.monotonic() - started < BOUND
    assert server.request_count() == 1  # the attempt really ran
    assert "timeout" in str(caught.value) or "deadline" in str(caught.value)


def test_provider_that_never_replies_is_bounded(world):
    _bounded_failure(world, Hang())


def test_header_trickling_provider_is_bounded(world):
    _bounded_failure(world, TrickleHeaders())


def test_stalled_stream_is_bounded(world):
    first = '{"choices": [{"delta": {"content": "he"}}]}'
    server = world.server(Sse(events=(first,), then="stall"))
    rt = world.runtime({"lunaroute": server})
    started = time.monotonic()
    with use_runtime(rt):
        chunks = stream(gen("proc.stream_luna"))
        assert next(chunks).text == "he"
        with pytest.raises(StreamInterrupted):
            next(chunks)
    assert time.monotonic() - started < BOUND
    assert [r.outcome for r in world.rows(rt)] == ["interrupted"]


# -- G8 ---------------------------------------------------------------------------------------------


def test_stream_trickling_an_incomplete_first_event_falls_back(world):
    # never silent (so the read limit cannot save it): only the per-attempt bound can abandon it
    luna = world.server(SseTrickle(b'data: {"choices": [' + b" " * 600))
    olla = world.server()
    rt = world.runtime({"lunaroute": luna, "ollama": olla})
    started = time.monotonic()
    with use_runtime(rt):
        chunks = list(stream(gen("proc.stream")))
    assert time.monotonic() - started < BUDGETS["attempt_s"] + 0.5
    assert "".join(c.text for c in chunks) == "hello world"
    assert chunks[-1].done and chunks[-1].usage.fallback_used is True and chunks[-1].usage.model == "ollama.chat"
    assert luna.request_count() == 1 and olla.request_count() == 1


def test_stream_over_http_with_fallback_before_first_chunk(world):
    luna = world.server(Respond(status=503))
    olla = world.server()
    rt = world.runtime({"lunaroute": luna, "ollama": olla})
    with use_runtime(rt):
        chunks = list(stream(gen("proc.stream")))
    assert [c.index for c in chunks[:-1]] == [0, 1] and chunks[-1].done
    assert "".join(c.text for c in chunks) == "hello world"
    assert (chunks[-1].usage.input_tokens, chunks[-1].usage.output_tokens) == (3, 2)
    assert chunks[-1].usage.fallback_used and olla.requests[0].json["stream"] is True
    # and with no failure the primary streams it
    luna = world.server()
    rt = world.runtime({"lunaroute": luna, "ollama": world.server()})
    with use_runtime(rt):
        chunks = list(stream(gen("proc.stream")))
    assert chunks[-1].usage.fallback_used is False and chunks[-1].usage.model == "lunaroute.chat"


TEXTLESS_STREAMS = (
    '{"choices": []}',
    '{"choices": [{"delta": {"reasoning_content": "x"}}]}',
    '{"choices": [{"delta": {"content": ""}}]}',
    '{"choices": [{"delta": {"role": "assistant"}}]}',
)


@pytest.mark.parametrize("event", TEXTLESS_STREAMS)
def test_textless_stream_falls_back_to_the_next_model(world, event):
    luna = world.server(Sse(events=(event,)))
    olla = world.server()
    rt = world.runtime({"lunaroute": luna, "ollama": olla})
    with use_runtime(rt):
        chunks = list(stream(gen("proc.stream")))
    assert "".join(c.text for c in chunks) == "hello world"
    assert chunks[-1].done and chunks[-1].usage.model == "ollama.chat"
    assert chunks[-1].usage.fallback_used is True
    assert luna.request_count() == 1 and olla.request_count() == 1
    assert [(r.outcome, r.model, r.error_kind) for r in world.rows(rt)] == [
        ("failed", "lunaroute.chat", "invalid_response"), ("ok", "ollama.chat", None)]


def test_empty_chat_reply_falls_back(world):
    empty = {"choices": [{"message": {"role": "assistant", "content": ""}}]}
    luna = world.server(Respond(headers=(("Content-Type", "application/json"),),
                                body=json.dumps(empty).encode()))
    olla = world.server()
    rt = world.runtime({"lunaroute": luna, "ollama": olla})
    with use_runtime(rt):
        result = generate(gen("proc.gen"))
    assert result.text == "ok-reply"
    assert result.usage.model == "ollama.chat" and result.usage.fallback_used is True
    assert luna.request_count() == 1 and olla.request_count() == 1
    assert [(r.outcome, r.model, r.error_kind) for r in world.rows(rt)] == [
        ("failed", "lunaroute.chat", "invalid_response"), ("ok", "ollama.chat", None)]


# -- G9 ---------------------------------------------------------------------------------------------

SENTINELS = ("SENTINEL-MESSAGE-7f3a", "SENTINEL-OPTION-1d42", "sk-SENTINEL-KEY-91c2", "SENTINEL-REPLY-55d0",
             "SENTINEL-ERRBODY-aa01", "SENTINEL-HEADER-3b9e", "SENTINEL-STATUS-LINE-c4e8", str(VECTOR_VALUE))
MESSAGE, OPTION, KEY, REPLY, ERRBODY, HEADER, STATUS, _ = SENTINELS
FAILING = Respond(status=500, headers=(("X-Reflect", HEADER),), body=ERRBODY.encode())
BAD_STATUS_LINE = Raw(f"HTTP/1.1 {STATUS}\r\n\r\n".encode())


def _leaks(text: str) -> list[str]:
    return [s for s in SENTINELS if s in text]


def test_no_payload_prompt_or_key_in_logs_or_errors(world, caplog):
    caplog.set_level(logging.DEBUG)  # root, and the `afi` tree that the module's loggers hang under
    caplog.set_level(logging.DEBUG, logger="afi")
    raised: list[BaseException] = []
    sinks = []

    def scenario(luna, olla, call):
        servers = {"lunaroute": world.server(openai_handler(luna, reply_header=("X-Reflect", HEADER))),
                   "ollama": world.server(openai_handler(olla, reply_header=("X-Reflect", HEADER)))}
        rt = world.runtime(servers, api_key=KEY)
        try:
            with use_runtime(rt):
                call()
        except Exception as exc:  # noqa: BLE001 - collected, then checked for leaks
            raised.append(exc)
        sinks.append(rt)

    reply = {"*": f"reply:{REPLY}"}
    # success, fallback, total failure
    scenario(reply, reply, lambda: generate(gen(text=MESSAGE)))
    scenario({"*": FAILING}, reply, lambda: generate(gen(text=MESSAGE)))
    scenario({"*": BAD_STATUS_LINE}, {"*": FAILING}, lambda: generate(gen(text=MESSAGE)))
    # stream: success, fallback, total failure
    scenario(reply, reply, lambda: list(stream(gen("proc.stream", text=MESSAGE))))
    scenario({"*": FAILING}, reply, lambda: list(stream(gen("proc.stream", text=MESSAGE))))
    scenario({"*": FAILING}, {"*": BAD_STATUS_LINE}, lambda: list(stream(gen("proc.stream", text=MESSAGE))))
    # decide: success on logprobs, an unusable answer that falls back, total failure
    options = [OPTION, "autre option"]
    scenario({"*": 'logprobs:{"A": -0.1, "B": -2.0}'}, reply, lambda: decide(pick(options=options)))
    scenario(reply, {"*": f"reply:{OPTION}"}, lambda: decide(pick(options=options)))
    scenario(reply, reply, lambda: decide(pick(options=options)))
    # embed: success, wrong size then fallback, total failure
    scenario({"*": "ok"}, {"*": "ok"}, lambda: embed(embedding()))
    scenario({"*": "wrong_dims"}, {"*": "ok"}, lambda: embed(embedding()))
    scenario({"*": FAILING}, {"*": BAD_STATUS_LINE}, lambda: embed(embedding()))
    # a validation error of a contract model
    try:
        GenerateRequest(task="Not A Task", messages=[{"role": "user", "content": MESSAGE}])
    except ValidationError as exc:
        raised.append(exc)
        assert _leaks(str(exc)) == [] and _leaks(repr(exc.errors())) == []
    try:
        DecideRequest(task="proc.pick", messages=PUBLIC, options=[OPTION, OPTION], options_level="public")
    except ValidationError as exc:
        raised.append(exc)
        assert _leaks(str(exc)) == [] and _leaks(repr(exc.errors())) == []

    assert any(isinstance(e, NoModelAvailable) for e in raised) and any(isinstance(e, ValidationError) for e in raised)
    assert any(r.name.startswith("afi.inference") for r in caplog.records)  # the logs were really captured
    formatter = logging.Formatter()
    for record in caplog.records:
        assert _leaks(formatter.format(record) + str(record.msg) + repr(record.args)) == [], record.name
    for exc in raised:
        assert _leaks(str(exc) + repr(exc) + "".join(traceback.format_exception(exc))) == []
    for rt in sinks:
        for row in world.rows(rt):
            assert _leaks(row.model_dump_json()) == []


# -- G10 --------------------------------------------------------------------------------------------


def test_database_down_does_not_delay_or_fail_calls(world, caplog):
    caplog.set_level(logging.WARNING, logger="afi.inference.meter")
    sink = SqlSink(database_url="postgresql+psycopg://x:y@127.0.0.1:1/z", statement_timeout_ms=500)
    meter = AsyncMeter(sink, flush_interval_s=0.05)
    rt = world.runtime({"lunaroute": world.server()}, meter=meter)
    with use_runtime(rt):
        for _ in range(10):
            started = time.monotonic()
            assert generate(gen("proc.only_luna")).text == "ok-reply"
            assert time.monotonic() - started < BOUND
    meter.flush(10.0)
    deadline = time.monotonic() + 10.0
    while meter.stats()["lost"] < 10 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert meter.stats()["lost"] >= 10
    assert any(r.levelno == logging.WARNING and r.name == "afi.inference.meter" for r in caplog.records)


# -- G11 --------------------------------------------------------------------------------------------


def test_task_changes_model_by_configuration_only(world, tmp_path):
    luna = world.server()
    request = gen("proc.only_luna")
    served = {}
    for primary in ("lunaroute.chat", "lunaroute.chat2"):  # the only difference is one line of the registry
        rt = world.runtime({"lunaroute": luna}, registry=write_standard_registry(tmp_path, primary=primary,
                                                                                 name=primary))
        with use_runtime(rt):
            served[primary] = generate(request).usage.model
    assert served == {"lunaroute.chat": "lunaroute.chat", "lunaroute.chat2": "lunaroute.chat2"}
    assert [r.json["model"] for r in luna.requests] == ["luna-chat", "luna-chat-2"]
    # a third primary on another provider with another wire shape: the same request, the same one-line change
    claude = world.server(anthropic_handler({"*": "reply:from-anthropic"}))
    rt = world.runtime({"lunaroute": luna, "anthropic": claude}, registry=write_standard_registry(
        tmp_path, primary="anthropic.chat", name="anthropic.chat"))
    with use_runtime(rt):
        reply = generate(request)
    assert (reply.text, reply.usage.model, reply.usage.provider) == ("from-anthropic", "anthropic.chat", "anthropic")
    assert [r.path for r in claude.requests] == ["/v1/messages"]  # the Messages path, not /chat/completions
    assert claude.requests[0].json["model"] == "claude-chat"
    assert claude.requests[0].headers["x-api-key"] == FAKE_KEY and "authorization" not in claude.requests[0].headers
    assert luna.request_count() == 2  # the Anthropic call did not touch the first server


def _shipped_registry_with(tmp_path, *, enable: str, task: str, model: str):
    """A copy of the shipped registry with one model switched on and one task line pointed at it."""
    shipped = yaml.safe_load(REGISTRY_FILE.read_text(encoding="utf-8"))
    raw = yaml.safe_load(REGISTRY_FILE.read_text(encoding="utf-8"))
    for entry in raw["models"]:
        if entry["id"] == enable:
            entry["enabled"] = True
    for entry in raw["tasks"]:
        if entry["task"] == task:
            entry["model"] = model
    assert [t for t, u in zip(shipped["tasks"], raw["tasks"], strict=True) if t != u] == [
        next(t for t in shipped["tasks"] if t["task"] == task)]  # the only task line that differs
    path = tmp_path / f"{enable}.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def test_one_line_switch_to_openai_through_build_runtime(world, tmp_path):
    openai = world.server(openai_handler({"*": "reply:from-openai"}))
    registry = _shipped_registry_with(tmp_path, enable="openai.chat", task="proc.summarise", model="openai.chat")
    # the runtime builds its own adapters and client from the settings: no code and no injected adapter
    rt = world.runtime({"openai": openai.url + "/v1"}, registry=registry, real_adapters=True)
    with use_runtime(rt):
        reply = generate(gen("proc.summarise"))
    assert (reply.text, reply.usage.model, reply.usage.provider) == ("from-openai", "openai.chat", "openai")
    (sent,) = openai.requests
    assert sent.path == "/v1/chat/completions" and sent.json["model"] == "to-confirm-openai-chat"
    assert sent.headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_one_line_switch_to_anthropic_through_build_runtime(world, tmp_path):
    claude = world.server(anthropic_handler({"*": "reply:from-anthropic"}))
    registry = _shipped_registry_with(tmp_path, enable="anthropic.chat", task="proc.summarise",
                                      model="anthropic.chat")
    rt = world.runtime({"anthropic": claude}, registry=registry, real_adapters=True)
    with use_runtime(rt):
        reply = generate(gen("proc.summarise"))
        streamed = list(stream(gen("proc.summarise")))
    assert (reply.text, reply.usage.model) == ("from-anthropic", "anthropic.chat")
    assert "".join(c.text for c in streamed if hasattr(c, "text")) == "from-anthropic"
    assert [r.path for r in claude.requests] == ["/v1/messages", "/v1/messages"]
    assert claude.requests[0].json["model"] == "to-confirm-anthropic-chat"


# -- the cache stays out of the way of a refused call, and is used for a cacheable one ----------------


def test_public_call_is_cached_and_a_confidential_call_is_not(world):
    luna, olla = world.server(), world.server()
    cache = MemoryCache()
    seen: list[str] = []
    real_set = cache.set
    cache.set = lambda key, value, ttl_s: (seen.append(key), real_set(key, value, ttl_s))[1]  # type: ignore[method-assign]
    bounded = BoundedCache(cache, breaker_s=5.0)
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, cache=bounded)
    try:
        with use_runtime(rt):
            generate(gen())
            assert generate(gen()).usage.cached is True
            generate(gen(level="confidential"))
            generate(gen(level="confidential"))
        assert len(seen) == 1 and luna.request_count() == 1 and olla.request_count() == 2
    finally:
        bounded.close()

