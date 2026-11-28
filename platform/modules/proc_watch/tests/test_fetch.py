"""PortalFetcher against loopback servers started inside each test. No real name lookup, no outside address."""
import signal
import socket
import ssl
import threading
import time

import pytest
import trustme

from modules.proc_watch import fetch as fetch_module
from modules.proc_watch.contract import (
    FetchContentRefused, FetchDeadline, FetchHttpStatus, FetchNetwork, FetchRedirect, FetchRefused, FetchTooLarge)
from modules.proc_watch.fetch import PortalFetcher
from modules.proc_watch.settings import WatchSettings

HOST = "portail.invalid"
URL = f"https://{HOST}/avis?page=1"
MARGIN = 0.75
PAGE_BYTES = 10_000


@pytest.fixture(autouse=True)
def guard():
    """Per-test timeout (alarm) and a check that no thread started by the test is left running."""
    before = set(threading.enumerate())

    def on_alarm(signum, frame):
        raise TimeoutError("test timeout")

    old = signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(20)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, old)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        leftover = [t for t in threading.enumerate() if t not in before and t.is_alive()]
        if not leftover:
            return
        time.sleep(0.05)
    pytest.fail(f"threads left running: {leftover}")


def make_settings(**overrides):
    values = dict(listing_url=f"https://{HOST}/avis", fetch_seconds=2, read_seconds=0.5, page_bytes=PAGE_BYTES)
    values.update(overrides)
    return WatchSettings(_env_file=None, **values)


class Server:
    """Plain or TLS loopback server; `handler(conn, server)` runs once per connection, serially."""

    def __init__(self, handler, context=None):
        self.handler = handler
        self.context = context
        self.stop = threading.Event()
        self.requests: list[bytes] = []
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.listener.settimeout(0.1)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def _serve(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except (TimeoutError, OSError):
                continue
            try:
                conn.settimeout(5)
                if self.context:
                    conn = self.context.wrap_socket(conn, server_side=True)
                self.handler(conn, self)
            except Exception:  # noqa: BLE001 - the client may hang up at any point
                pass
            finally:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass

    def read_request(self, conn) -> bytes:
        data = b""
        while b"\r\n\r\n" not in data:
            piece = conn.recv(4096)
            if not piece:
                break
            data += piece
        self.requests.append(data)
        return data

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(5)
        self.listener.close()
        assert not self.thread.is_alive()


def respond(head: bytes, body: bytes = b""):
    def handler(conn, server):
        server.read_request(conn)
        conn.sendall(head + body)
    return handler


def ok(body: bytes, extra: bytes = b"", ctype: bytes = b"text/html; charset=utf-8"):
    head = b"HTTP/1.1 200 OK\r\nContent-Type: " + ctype + b"\r\nContent-Length: %d\r\n" % len(body) + extra + b"\r\n"
    return respond(head, body)


def plain_fetcher(server, settings=None, **kw):
    return PortalFetcher(settings or make_settings(), resolver=lambda host: [("127.0.0.1", server.port)],
                         wrap_tls=lambda sock, host: sock, **kw)


def drip(conn, server, prefix: bytes, payload: bytes, pause: float = 0.4):
    server.read_request(conn)
    conn.sendall(prefix)
    for i in range(len(payload)):
        conn.sendall(payload[i:i + 1])
        if server.stop.wait(pause):
            return


def test_happy_path_returns_body():
    with Server(ok(b"<html>fictif</html>")) as server:
        assert plain_fetcher(server).get(URL) == b"<html>fictif</html>"


def test_refuses_http_foreign_host_userinfo_port():
    calls = []
    fetcher = PortalFetcher(make_settings(), resolver=lambda host: calls.append(host) or [("127.0.0.1", 1)],
                            wrap_tls=lambda sock, host: sock)
    for bad in (f"http://{HOST}/avis", "https://autre.invalid/avis", f"https://user@{HOST}/avis",
                f"https://user:pw@{HOST}/avis", f"https://{HOST}:8443/avis", f"ftp://{HOST}/avis", "/avis"):
        with pytest.raises(FetchRefused):
            fetcher.get(bad)
    assert calls == []
    unconfigured = PortalFetcher(WatchSettings(_env_file=None, listing_url=None), resolver=lambda h: calls.append(h))
    with pytest.raises(FetchRefused):
        unconfigured.get(URL)
    assert calls == []


def test_redirect_is_not_followed():
    head = b"HTTP/1.1 301 Moved Permanently\r\nLocation: https://portail.invalid/ailleurs\r\nContent-Length: 0\r\n\r\n"
    with Server(respond(head)) as server:
        with pytest.raises(FetchRedirect):
            plain_fetcher(server).get(URL)
        assert len(server.requests) == 1


def test_non_200_status_refused():
    with Server(respond(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")) as server:
        with pytest.raises(FetchHttpStatus):
            plain_fetcher(server).get(URL)


def test_compressed_or_non_html_body_refused():
    with Server(ok(b"x", extra=b"Content-Encoding: gzip\r\n")) as server:
        with pytest.raises(FetchContentRefused):
            plain_fetcher(server).get(URL)
    with Server(ok(b"{}", ctype=b"application/json")) as server:
        with pytest.raises(FetchContentRefused):
            plain_fetcher(server).get(URL)
    with Server(ok(b"x", extra=b"Content-Encoding: identity\r\n")) as server:
        assert plain_fetcher(server).get(URL) == b"x"


def test_content_length_over_cap_refused_before_reading():
    head = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n" % (PAGE_BYTES + 1)

    def handler(conn, server):
        server.read_request(conn)
        conn.sendall(head)  # no body: a client that waited for it would hit the deadline instead
        server.stop.wait(3)

    with Server(handler) as server:
        start = time.monotonic()
        with pytest.raises(FetchTooLarge):
            plain_fetcher(server).get(URL)
        assert time.monotonic() - start < 1


def test_body_cap_boundary():
    with Server(ok(b"a" * PAGE_BYTES)) as server:
        assert len(plain_fetcher(server).get(URL)) == PAGE_BYTES

    def chunked(size_a, size_b):
        def handler(conn, server):
            server.read_request(conn)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nTransfer-Encoding: chunked\r\n\r\n")
            for size in (size_a, size_b):
                conn.sendall(b"%x\r\n" % size + b"a" * size + b"\r\n")
            conn.sendall(b"0\r\n\r\n")
        return handler

    with Server(chunked(6000, PAGE_BYTES - 6000)) as server:
        assert len(plain_fetcher(server).get(URL)) == PAGE_BYTES
    with Server(chunked(6000, PAGE_BYTES - 6000 + 1)) as server:
        with pytest.raises(FetchTooLarge):
            plain_fetcher(server).get(URL)


def test_slow_headers_hit_page_budget_on_loopback():
    def handler(conn, server):
        drip(conn, server, b"HTTP/1.1 200 OK\r\n", b"X-Slow-Header-Padding-Bytes-" * 10)

    with Server(handler) as server:
        start = time.monotonic()
        with pytest.raises(FetchDeadline):
            plain_fetcher(server).get(URL)
        assert time.monotonic() - start <= 2 + MARGIN


def test_slow_body_hits_page_budget_on_loopback():
    head = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 5000\r\n\r\n"

    def handler(conn, server):
        drip(conn, server, head, b"a" * 200)

    with Server(handler) as server:
        start = time.monotonic()
        with pytest.raises(FetchDeadline):
            plain_fetcher(server).get(URL)
        assert time.monotonic() - start <= 2 + MARGIN


def test_slow_resolver_hits_page_budget():
    release = threading.Event()

    def slow(host):
        release.wait(5)
        return [("127.0.0.1", 1)]

    fetcher = PortalFetcher(make_settings(), resolver=slow, wrap_tls=lambda sock, host: sock)
    start = time.monotonic()
    try:
        with pytest.raises(FetchDeadline):
            fetcher.get(URL)
        assert time.monotonic() - start <= 2 + MARGIN
    finally:
        release.set()


def test_resolver_failure_is_a_network_error():
    def broken(host):
        raise OSError("secret peer text")

    with pytest.raises(FetchNetwork) as info:
        PortalFetcher(make_settings(), resolver=broken).get(URL)
    assert info.value.__cause__ is None and "secret" not in str(info.value)


def test_network_errors_carry_no_text():
    def handler(conn, server):
        server.read_request(conn)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Ty")

    with Server(handler) as server:
        with pytest.raises(FetchNetwork) as info:
            plain_fetcher(server).get(URL)
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert str(info.value) == FetchNetwork().args[0]


def test_connection_refused_is_a_network_error():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()
    fetcher = PortalFetcher(make_settings(), resolver=lambda h: [("127.0.0.1", port)],
                            wrap_tls=lambda sock, host: sock)
    with pytest.raises(FetchNetwork):
        fetcher.get(URL)


def test_sends_identity_encoding_and_generic_agent():
    with Server(ok(b"x")) as server:
        plain_fetcher(server).get(URL)
    lines = server.requests[0].decode().split("\r\n")
    assert lines[0] == "GET /avis?page=1 HTTP/1.1"
    headers = {line.split(":", 1)[0].lower(): line.split(":", 1)[1].strip() for line in lines[1:] if ":" in line}
    assert headers["accept-encoding"] == "identity"
    assert headers["user-agent"] == "afi-rassed-watch/1"
    assert headers["host"] == HOST and headers["accept"] == "text/html"
    assert "cookie" not in headers and "authorization" not in headers


def test_default_transport_is_verified_tls(monkeypatch):
    seen = {}

    class FakeContext:
        def wrap_socket(self, sock, server_hostname=None):
            seen["server_hostname"] = server_hostname
            return sock

    monkeypatch.setattr(ssl, "create_default_context", lambda *a, **k: FakeContext())
    with Server(ok(b"x")) as server:
        fetcher = PortalFetcher(make_settings(), resolver=lambda host: [("127.0.0.1", server.port)])
        assert fetcher.get(URL) == b"x"
    assert seen == {"server_hostname": HOST}


def test_tls_certificate_is_verified():
    authority = trustme.CA()
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    authority.issue_cert(HOST).configure_cert(server_context)
    with Server(ok(b"<html>tls</html>"), context=server_context) as server:
        resolver = lambda host: [("127.0.0.1", server.port)]  # noqa: E731
        trusting = ssl.create_default_context()
        authority.configure_trust(trusting)
        good = PortalFetcher(make_settings(), resolver=resolver,
                             wrap_tls=lambda sock, host: trusting.wrap_socket(sock, server_hostname=host))
        assert good.get(URL) == b"<html>tls</html>"
        # the default transport does not trust the throwaway certificate: verification is on
        with pytest.raises(FetchNetwork):
            PortalFetcher(make_settings(), resolver=resolver).get(URL)
        # the right certificate for another host name is refused as well
        wrong_name = PortalFetcher(
            make_settings(), resolver=resolver,
            wrap_tls=lambda sock, host: trusting.wrap_socket(sock, server_hostname="autre.invalid"))
        with pytest.raises(FetchNetwork):
            wrong_name.get(URL)


def test_tests_never_use_the_system_resolver(monkeypatch):
    real = socket.getaddrinfo

    def forbidden(host, *args, **kwargs):
        if host != "127.0.0.1":  # connecting to a numeric address is not a name lookup
            pytest.fail(f"system resolver used for {host}")
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    with Server(ok(b"fictif")) as server:
        assert plain_fetcher(server).get(URL) == b"fictif"


def test_connect_stall_is_bounded_by_the_connect_timeout():
    """A listener that never accepts, with its backlog full: only the connect timeout can end the attempt.

    The watchdog tracks no socket before the connection exists, so without the timeout the call hangs."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(0)
    port = listener.getsockname()[1]
    fillers = []
    try:
        stalled = False
        for _ in range(10):
            try:
                fillers.append(socket.create_connection(("127.0.0.1", port), timeout=0.3))
            except OSError:
                stalled = True
                break
        assert stalled, "the backlog could not be filled on this machine"
        fetcher = PortalFetcher(make_settings(), resolver=lambda host: [("127.0.0.1", port)],
                                wrap_tls=lambda sock, host: sock)
        start = time.monotonic()
        with pytest.raises((FetchNetwork, FetchDeadline)):
            fetcher.get(URL)
        assert time.monotonic() - start <= 2 + MARGIN
    finally:
        for sock in fillers:
            sock.close()
        listener.close()


def test_tls_handshake_stall_hits_page_budget():
    """The peer accepts the TCP connection and never completes the handshake, one case silent, one dripping.

    The TLS layer here ignores the socket timeout (it clears it), so only the watchdog on the tracked raw
    socket (tracked before the handshake, since wrapping detaches it) can end the handshake."""

    def untimed_tls(sock, host):
        sock.settimeout(None)
        return ssl.create_default_context().wrap_socket(sock, server_hostname=host)

    def silent(conn, server):
        server.stop.wait(5)

    def dripping(conn, server):
        # a handshake record header announcing 4096 bytes, then one byte at a time, each gap under read_seconds
        conn.sendall(b"\x16\x03\x03\x10\x00")
        for _ in range(4096):
            conn.sendall(b"\x00")
            if server.stop.wait(0.2):
                return

    for handler in (silent, dripping):
        with Server(handler) as server:
            fetcher = PortalFetcher(make_settings(), resolver=lambda host: [("127.0.0.1", server.port)],
                                    wrap_tls=untimed_tls)
            start = time.monotonic()
            with pytest.raises((FetchDeadline, FetchNetwork)):
                fetcher.get(URL)
            assert time.monotonic() - start <= 2 + MARGIN


def test_read_seconds_bounds_a_stall_inside_the_page_budget():
    """Gaps longer than read_seconds but a total inside fetch_seconds: the fetch fails after about read_seconds."""
    head = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 3\r\n\r\n"

    def handler(conn, server):
        drip(conn, server, head, b"abc", pause=0.6)  # the whole page would arrive in about 1.2 s

    with Server(handler) as server:
        fetcher = plain_fetcher(server, make_settings(fetch_seconds=4, read_seconds=0.3))
        start = time.monotonic()
        with pytest.raises((FetchDeadline, FetchNetwork)):
            fetcher.get(URL)
        assert time.monotonic() - start < 1.0
