"""The guarded HTTP client against local fake servers (127.0.0.1 only). Fake values only."""
import logging
import socket
import threading
import time

import pytest

from modules.inference.adapters import http_client
from modules.inference.adapters.base import Budget, ProviderError
from modules.inference.adapters.http_client import GuardedHttpClient
from modules.inference.tests.fake_http_server import (
    BigHead, Close, FakeHTTPServer, Hang, InterimFlood, Raw, Respond, TrickleBody, TrickleStatus,
    TrickleHeaders,
)

CONNECT_S, READ_S, DEADLINE_S = 0.3, 0.3, 0.6
FAKE_KEY = "fake-key-do-not-use-0000"


def budget(deadline_s: float = DEADLINE_S) -> Budget:
    return Budget(connect_s=CONNECT_S, read_s=READ_S, deadline=time.monotonic() + deadline_s)


def client(**kwargs) -> GuardedHttpClient:
    kwargs.setdefault("is_local", lambda host, addresses: True)
    return GuardedHttpClient(**kwargs)


def to_loopback(host, port, *args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]


@pytest.fixture
def serve():
    servers: list[FakeHTTPServer] = []

    def start(handler, **kwargs) -> FakeHTTPServer:
        server = FakeHTTPServer(handler, **kwargs)
        servers.append(server)
        return server

    yield start
    for server in servers:
        started = time.monotonic()
        server.stop()
        assert time.monotonic() - started < 1.0


@pytest.fixture
def sockets_created(monkeypatch):
    created: list[int] = []
    real = http_client._create_socket

    def spy(family):
        created.append(family)
        return real(family)

    monkeypatch.setattr(http_client, "_create_socket", spy)
    return created


def post(server, *, path="/v1/chat", headers=None, body=b"{}", require_local=False, cli=None,
         read_headers=frozenset(), **budget_kwargs):
    return (cli or client()).post(server.url + path, headers or {}, body, budget(**budget_kwargs),
                                  require_local=require_local, read_headers=read_headers)


def expect_bounded(server, kinds=("deadline", "timeout"), **kwargs) -> None:
    started = time.monotonic()
    with pytest.raises(ProviderError) as info:
        with post(server, **kwargs) as response:
            for _ in response.iter_bytes():
                pass
    assert time.monotonic() - started < DEADLINE_S + 0.5
    assert info.value.kind in kinds


def test_posts_body_and_headers_and_reads_response(serve):
    server = serve(Respond(200, [("Content-Type", "application/json")], b'{"ok": true}'))
    with post(server, path="/v1/chat?x=1", headers={"Authorization": f"Bearer {FAKE_KEY}"},
              body=b'{"a": 1}') as response:
        assert response.status == 200
        assert response.content_type == "application/json"
        assert response.read(1000) == b'{"ok": true}'
    seen = server.requests[0]
    assert (seen.method, seen.path, seen.body, seen.json) == ("POST", "/v1/chat?x=1", b'{"a": 1}', {"a": 1})
    assert seen.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert seen.headers["connection"] == "close"
    assert seen.headers["content-length"] == "8"
    assert seen.headers["host"] == f"127.0.0.1:{server.port}"


def test_chunked_body_is_decoded(serve):
    server = serve(Respond(200, body=b"hello chunked world", chunked=True))
    with post(server) as response:
        assert b"".join(response.iter_bytes()) == b"hello chunked world"


def test_trickled_status_line_is_bounded(serve):
    expect_bounded(serve(TrickleStatus()))


def test_trickled_headers_are_bounded(serve):
    expect_bounded(serve(TrickleHeaders()))


def test_interim_response_flood_is_bounded(serve):
    expect_bounded(serve(InterimFlood()))


def test_trickled_body_is_bounded(serve):
    expect_bounded(serve(TrickleBody()))


def test_silent_server_is_bounded(serve):
    expect_bounded(serve(Hang()))


def test_slow_resolver_is_bounded(serve):
    release = threading.Event()

    def slow(host, port, *args, **kwargs):
        release.wait(10)
        return to_loopback(host, port)

    server = serve(Respond())
    started = time.monotonic()
    try:
        with pytest.raises(ProviderError) as info:
            post(server, cli=client(resolver=slow))
        assert time.monotonic() - started < DEADLINE_S + 0.5
        assert info.value.kind in ("deadline", "timeout")
    finally:
        release.set()


def test_require_local_refuses_before_connect(serve, sockets_created):
    server = serve(Respond())
    with pytest.raises(ProviderError) as info:
        post(server, require_local=True, headers={"Authorization": f"Bearer {FAKE_KEY}"},
             cli=client(is_local=lambda host, addresses: False))
    assert info.value.kind == "not_local"
    assert sockets_created == []
    assert server.connection_count == 0 and server.requests == []


def test_plain_http_to_localhost_resolving_to_non_loopback_sends_nothing(serve, sockets_created):
    server = serve(Respond())

    def public(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.9", port))]

    with pytest.raises(ProviderError) as info:
        client(resolver=public).post(f"http://localhost:{server.port}/x", {"Authorization": FAKE_KEY}, b"{}",
                                     budget(), require_local=False)
    assert info.value.kind == "not_local"
    assert sockets_created == []
    assert server.connection_count == 0


def test_plain_http_with_one_non_loopback_address_is_refused(serve, sockets_created):
    def mixed(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]

    server = serve(Respond())
    with pytest.raises(ProviderError) as info:
        post(server, cli=client(resolver=mixed))
    assert info.value.kind == "not_local" and sockets_created == []


def test_plain_http_to_loopback_is_allowed(serve):
    server = serve(Respond(200, body=b"x"))
    with post(server, require_local=True) as response:
        assert response.status == 200
    assert len(server.requests) == 1


def test_ipv4_mapped_loopback_counts_as_loopback():
    assert http_client._is_loopback("::ffff:127.0.0.1")
    assert http_client._is_loopback("::1")
    assert not http_client._is_loopback("::ffff:10.0.0.1")
    assert not http_client._is_loopback("169.254.169.254")
    assert not http_client._is_loopback("not-an-ip")


def test_connects_to_the_checked_address(serve):
    server = serve(Respond(200, body=b"ok"))
    answers = [[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", server.port))],
               [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.9", server.port))]]
    calls: list[str] = []

    def changing(host, port, *args, **kwargs):
        calls.append(host)
        return answers[min(len(calls) - 1, 1)]

    with client(resolver=changing).post(f"http://models.test:{server.port}/x", {}, b"{}", budget(),
                                        require_local=True) as response:
        assert response.status == 200
    assert calls == ["models.test"]
    assert server.requests[0].headers["host"] == f"models.test:{server.port}"


def test_response_head_over_64_kib_is_invalid_response(serve):
    server = serve(BigHead(70_048))
    with pytest.raises(ProviderError) as info:
        post(server)
    assert info.value.kind == "invalid_response"


def test_response_head_boundary(serve):
    def by_path(request):
        sizes = {"/ok": BigHead(65_536), "/over": BigHead(65_537), "/body": BigHead(60 * 1024, b"x" * (1 << 20))}
        return sizes[request.path]

    server = serve(by_path)
    with post(server, path="/ok") as response:
        assert response.status == 200
    with pytest.raises(ProviderError) as info:
        post(server, path="/over")
    assert info.value.kind == "invalid_response"
    with post(server, path="/body", deadline_s=5) as response:
        assert len(response.read(2 << 20)) == 1 << 20


def test_head_without_terminator_past_the_limit_is_invalid_response(serve):
    server = serve(Raw(b"HTTP/1.1 200 OK\r\nX-Pad: " + b"a" * 70_000))
    with pytest.raises(ProviderError) as info:
        post(server)
    assert info.value.kind == "invalid_response"


def test_body_over_cap_is_invalid_response(serve):
    server = serve(Respond(200, body=b"x" * 2000))
    with post(server, cli=client(max_body_bytes=1000)) as response:
        with pytest.raises(ProviderError) as info:
            b"".join(response.iter_bytes())
    assert info.value.kind == "invalid_response"
    with post(server) as response:
        with pytest.raises(ProviderError) as info:
            response.read(1000)
    assert info.value.kind == "invalid_response"


def test_redirect_is_returned_not_followed(serve):
    target = serve(Respond(200, body=b"target"))
    server = serve(Respond(302, [("Location", target.url + "/elsewhere")]))
    with post(server) as response:
        assert response.status == 302
    assert target.connection_count == 0 and len(server.requests) == 1


def test_connection_refused_is_connect():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(ProviderError) as info:
        client().post(f"http://127.0.0.1:{port}/x", {}, b"{}", budget(), require_local=False)
    assert info.value.kind == "connect"


def test_early_close_is_connect(serve):
    with pytest.raises(ProviderError) as info:
        post(serve(Close()))
    assert info.value.kind == "connect"


def test_invalid_status_line_is_invalid_response(serve):
    with pytest.raises(ProviderError) as info:
        post(serve(Raw(b"NOT HTTP AT ALL\r\n\r\n")))
    assert info.value.kind == "invalid_response"


def test_truncated_body_is_invalid_response(serve):
    server = serve(Raw(b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nshort"))
    with post(server) as response:
        with pytest.raises(ProviderError) as info:
            b"".join(response.iter_bytes())
    assert info.value.kind == "invalid_response"


def test_extend_deadline_lets_a_slow_body_finish(serve):
    server = serve(TrickleBody(total=20))  # about one second
    with post(server) as response:
        response.extend_deadline(time.monotonic() + 5)
        assert b"".join(response.iter_bytes()) == b"x" * 20
    with post(server) as response:
        with pytest.raises(ProviderError) as info:
            b"".join(response.iter_bytes())
    assert info.value.kind in ("deadline", "timeout")


def test_extend_deadline_never_moves_earlier(serve):
    server = serve(TrickleBody(total=20))
    with post(server) as response:
        response.extend_deadline(time.monotonic() - 1)
        response.extend_deadline(time.monotonic() + 5)
        assert len(b"".join(response.iter_bytes())) == 20


@pytest.mark.parametrize("headers", [
    {"X-Task": "legal\r\nX-Injected: 1"},
    {"X-Task": "legal\nX-Injected: 1"},
    {"Authorization": f"Bearer {FAKE_KEY}\r\nX-Injected: 1"},
    {"X-Model\r\nX-Injected": "1"},
    {"Bad Name": "1"},
])
def test_header_injection_is_rejected_before_sending(serve, sockets_created, headers):
    server = serve(Respond())
    with pytest.raises(ProviderError) as info:
        post(server, headers=headers)
    assert info.value.kind == "client"
    assert sockets_created == [] and server.connection_count == 0


def test_bad_urls_are_client_errors(sockets_created):
    for url in ("ftp://127.0.0.1/x", "http:///x", "http://user:pw@127.0.0.1/x", "http://127.0.0.1/a b",
                "http://127.0.0.1/x\r\nHost: evil", "http://127.0.0.1:notaport/x"):
        with pytest.raises(ProviderError) as info:
            client().post(url, {}, b"{}", budget(), require_local=False)
        assert info.value.kind == "client", url
    assert sockets_created == []


def test_expired_budget_is_deadline(serve, sockets_created):
    expired = Budget(connect_s=1, read_s=1, deadline=time.monotonic() - 1)
    with pytest.raises(ProviderError) as info:
        client().post(serve(Respond()).url + "/x", {}, b"{}", expired, require_local=False)
    assert info.value.kind == "deadline" and sockets_created == []


def test_client_emits_no_log_records(serve, caplog):
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    ok = serve(Respond(200, body=b"fine"))
    with post(ok, headers={"Authorization": FAKE_KEY}) as response:
        response.read(100)
    for behaviour in (Hang(), TrickleBody(), Close(), Raw(b"junk\r\n\r\n"), BigHead(70_048)):
        with pytest.raises(ProviderError):
            with post(serve(behaviour)) as response:
                response.read(10)
    with pytest.raises(ProviderError):
        post(ok, require_local=True, cli=client(is_local=lambda h, a: False))
    assert caplog.records == []


def test_error_text_has_kind_and_status_only(serve):
    marker = "SECRET-PROMPT-MARKER"
    server = serve(Raw(f"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nX-Echo: {marker}\r\n\r\nab".encode()))
    with post(server, body=marker.encode(), headers={"Authorization": FAKE_KEY}) as response:
        with pytest.raises(ProviderError) as info:
            b"".join(response.iter_bytes())
    exc = info.value
    assert str(exc) == "invalid_response status=200"
    assert exc.args == ("invalid_response", 200)
    assert exc.__cause__ is None and exc.__suppress_context__
    for text in (str(exc), repr(exc)):
        assert marker not in text and FAKE_KEY not in text


def test_no_proxy_from_the_environment(serve, monkeypatch):
    other = serve(Respond(200, body=b"proxy"))
    monkeypatch.setenv("HTTP_PROXY", other.url)
    monkeypatch.setenv("http_proxy", other.url)
    server = serve(Respond(200, body=b"direct"))
    with post(server) as response:
        assert response.read(100) == b"direct"
    assert other.connection_count == 0


# -- response headers: only the ones the caller asked for ------------------------------------------

COST_HEADER = "X-Tapra-Cost-Tnd"


def test_header_returns_only_requested_names(serve):
    server = serve(Respond(200, [("Content-Type", "audio/wav"), (COST_HEADER, "0.034"),
                                 ("X-Tapra-Balance-Tnd", "1.966")], b"RIFF"))
    with post(server, read_headers=frozenset({"x-tapra-cost-tnd"})) as response:
        assert response.header(COST_HEADER) == "0.034"
        assert response.header("x-tapra-balance-tnd") is None  # not asked for
        assert response.content_type == "audio/wav"


def test_header_absent_when_not_requested(serve):
    server = serve(Respond(200, [(COST_HEADER, "0.034")], b"ok"))
    with post(server) as response:
        assert response.header(COST_HEADER) is None
        assert response.read(10) == b"ok"  # the body is read as usual


@pytest.mark.parametrize("length,kept", [(64, True), (65, False)])
def test_header_value_over_64_chars_is_absent(serve, length, kept):
    value = "a" * length
    server = serve(Respond(200, [(COST_HEADER, value)], b"ok"))
    with post(server, read_headers=frozenset({COST_HEADER.lower()})) as response:
        assert response.header(COST_HEADER) == (value if kept else None)


def test_header_value_with_non_ascii_is_absent(serve):
    server = serve(Respond(200, [(COST_HEADER, "caf\u00e9")], b"ok"))
    with post(server, read_headers=frozenset({COST_HEADER.lower()})) as response:
        assert response.header(COST_HEADER) is None


def test_default_post_reads_no_extra_headers(serve):
    server = serve(Respond(200, [(COST_HEADER, "0.034"), ("Retry-After", "7")], b"ok"))
    with post(server) as response:
        assert response.header(COST_HEADER) is None and response.header("retry-after") is None


def test_abort_closes_socket_preempted(serve, monkeypatch):
    """A set `Budget.abort` ends a call waiting on a silent server as `preempted`, well before its deadline,
    and the socket is closed."""
    closed: list[bool] = []
    real_close = http_client._Connection.close
    monkeypatch.setattr(http_client._Connection, "close",
                        lambda self: (closed.append(True), real_close(self))[1])
    abort = threading.Event()
    threading.Timer(0.15, abort.set).start()
    started = time.monotonic()
    with pytest.raises(ProviderError) as info:
        client().post(serve(Hang()).url + "/v1/chat", {}, b"{}",
                      Budget(connect_s=30, read_s=30, deadline=time.monotonic() + 30, abort=abort),
                      require_local=False)
    assert info.value.kind == "preempted" and not info.value.retryable
    assert 0.14 <= time.monotonic() - started < 2.0
    assert closed


def test_abort_already_set_opens_no_socket(serve, sockets_created):
    abort = threading.Event()
    abort.set()
    with pytest.raises(ProviderError) as info:
        client().post(serve(Hang()).url + "/v1/chat", {}, b"{}",
                      Budget(connect_s=1, read_s=1, deadline=time.monotonic() + 5, abort=abort),
                      require_local=False)
    assert info.value.kind == "preempted" and sockets_created == []


def test_abort_never_set_changes_nothing(serve):
    abort = threading.Event()
    with client().post(serve(Respond(200, body=b"fine")).url + "/v1/chat", {}, b"{}",
                       Budget(connect_s=1, read_s=1, deadline=time.monotonic() + 5, abort=abort),
                       require_local=False) as response:
        assert response.read(100) == b"fine"
