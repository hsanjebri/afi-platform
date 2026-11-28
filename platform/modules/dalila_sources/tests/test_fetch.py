"""The bounded fetcher against servers the test starts on 127.0.0.1 (never the network).

The address policy refuses loopback, so the tests inject a resolver mapping invented `*.test` hosts to 127.0.0.1 and
an address check that allows only 127.0.0.1. The production defaults are asserted by identity so that this
allowance exists only here.
"""

from __future__ import annotations

import gzip as gziplib
import inspect
import random
import logging
import socket
import threading
import time
import zlib

import pytest

from modules.dalila_sources.adapters import fetch as fetch_module
from modules.dalila_sources.adapters.address import AddressRefused, check_all_addresses
from modules.dalila_sources.adapters.fetch import Fetched, FetchFailed, Fetcher, Limits
from modules.dalila_sources.contract import ReasonClass
from modules.dalila_sources.tests.fake_server import (
    BigHead,
    Endless,
    EndlessHead,
    FakeServer,
    Gzip,
    Hang,
    Raw,
    Redirect,
    Respond,
    TrickleBody,
    TrickleHeaders,
)

CAP = 1000
MARKER = "zq9-marker-4417"
HTML = b"<html><head><title>Avis</title></head><body>bonjour</body></html>"
HTML_HEADERS = (("Content-Type", "text/html; charset=utf-8"),)


def make_limits(**overrides) -> Limits:
    values = dict(
        connect_timeout_s=1.0,
        read_timeout_s=1.0,
        deadline_s=5.0,
        max_redirects=3,
        max_head_bytes=65_536,
        max_body_bytes=CAP,
    )
    values.update(overrides)
    return Limits(**values)


class Resolver:
    """Answers per call: `answers` is a list of address lists (the last one repeats); records every call."""

    def __init__(self, *answers: list[str]):
        self.answers = answers or (["127.0.0.1"],)
        self.calls: list[tuple[str, int]] = []

    def __call__(self, host, port, *args, **kwargs):
        index = min(len(self.calls), len(self.answers) - 1)
        self.calls.append((host, port))
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in self.answers[index]]


def only_loopback(addresses) -> None:
    answer = list(addresses)
    if not answer or any(a != "127.0.0.1" for a in answer):
        raise AddressRefused("address_refused")


def make_fetcher(ports, *, resolver=None, limits=None, **kwargs) -> Fetcher:
    return Fetcher(
        limits or make_limits(),
        resolver=resolver or Resolver(),
        address_check=kwargs.pop("address_check", only_loopback),
        allowed_ports=frozenset(ports),
        user_agent="test-reader/1",
        **kwargs,
    )


class SpySocket(socket.socket):
    connects: list[tuple] = []

    def connect_ex(self, address):
        SpySocket.connects.append(tuple(address))
        return super().connect_ex(address)


@pytest.fixture
def spy(monkeypatch):
    SpySocket.connects = []
    monkeypatch.setattr(fetch_module, "_create_socket", lambda family: SpySocket(family, socket.SOCK_STREAM))
    return SpySocket


@pytest.fixture
def serve():
    servers: list[FakeServer] = []

    def start(handler, **kwargs) -> FakeServer:
        server = FakeServer(handler, **kwargs)
        servers.append(server)
        return server

    yield start
    for server in servers:
        started = time.monotonic()
        server.stop()
        assert time.monotonic() - started < 1.0


def url(server: FakeServer, path: str = "/", host: str = "a.test") -> str:
    return f"http://{host}:{server.port}{path}"


def html(body: bytes = HTML, **kwargs) -> Respond:
    return Respond(200, HTML_HEADERS, body, **kwargs)


def fail(fetcher: Fetcher, address: str, **kwargs) -> FetchFailed:
    with pytest.raises(FetchFailed) as info:
        fetcher.fetch(address, **kwargs)
    return info.value


# production defaults


def test_production_defaults_are_the_real_resolver_and_address_check():
    defaults = inspect.signature(Fetcher.__init__).parameters
    assert defaults["resolver"].default is socket.getaddrinfo
    assert defaults["address_check"].default is check_all_addresses
    assert defaults["allowed_ports"].default == frozenset({80, 443})
    fetcher = Fetcher(make_limits(), user_agent="x")
    assert fetcher._resolver is socket.getaddrinfo
    assert fetcher._address_check is check_all_addresses


def test_default_policy_refuses_loopback_server(serve):
    server = serve(html())
    # the real address check, an injected resolver answering loopback, and a literal loopback URL
    fetcher = Fetcher(
        make_limits(), resolver=Resolver(), allowed_ports=frozenset({server.port}), user_agent="x"
    )
    assert fail(fetcher, url(server)).reason == "address_refused"
    assert fail(fetcher, f"http://127.0.0.1:{server.port}/").reason == "address_refused"
    time.sleep(0.1)
    assert server.connection_count == 0


# plain behaviour


def test_plain_html_fetched(serve):
    server = serve(html())
    result = make_fetcher([server.port]).fetch(url(server, "/avis?q=1"), kind="html")
    assert isinstance(result, Fetched)
    assert result.body == HTML
    assert result.status == 200
    assert result.content_type == "text/html; charset=utf-8"
    assert result.final_url == url(server, "/avis?q=1")
    assert result.bytes_read == len(HTML)
    assert result.redirects == 0
    assert result.duration_ms >= 0
    request = server.requests[0]
    assert request.method == "GET"
    assert request.path == "/avis?q=1"
    assert request.headers["host"] == f"a.test:{server.port}"
    assert request.headers["user-agent"] == "test-reader/1"
    assert "gzip" in request.headers["accept-encoding"]
    assert request.headers["connection"] == "close"


def test_chunked_body_decoded(serve):
    server = serve(html(chunked=True))
    assert make_fetcher([server.port]).fetch(url(server)).body == HTML


def test_gzip_body_decoded(serve):
    server = serve(Gzip(HTML))
    result = make_fetcher([server.port]).fetch(url(server))
    assert result.body == HTML
    assert result.bytes_read == len(gziplib.compress(HTML)) or result.bytes_read > 0


def test_deflate_body_decoded(serve):
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        compressor = zlib.compressobj(wbits=wbits)
        packed = compressor.compress(HTML) + compressor.flush()
        server = serve(Respond(200, HTML_HEADERS + (("Content-Encoding", "deflate"),), packed))
        assert make_fetcher([server.port]).fetch(url(server)).body == HTML


@pytest.mark.parametrize("status", [404, 500, 304, 300])
def test_non_200_is_http_status(serve, status):
    server = serve(Respond(status, HTML_HEADERS, b"x"))
    error = fail(make_fetcher([server.port]), url(server))
    assert error.reason == "http_status"
    assert error.http_status == status
    assert str(error) == f"http_status status={status}"


def test_dns_failure_is_dns_failed(serve):
    def broken(host, port, *args, **kwargs):
        raise socket.gaierror(MARKER)

    assert fail(make_fetcher([80], resolver=broken), "http://a.test/").reason == "dns_failed"
    assert fail(make_fetcher([80], resolver=lambda *a, **k: []), "http://a.test/").reason == "dns_failed"


def test_connection_refused_is_connect_failed(serve):
    server = serve(html())
    port = server.port
    server.stop()
    assert fail(make_fetcher([port]), f"http://a.test:{port}/").reason == "connect_failed"


# G1


@pytest.mark.parametrize(
    "bad,reason",
    [
        ("ftp://a.test/", "scheme_refused"),
        ("file:///etc/passwd", "scheme_refused"),
        ("http://user@a.test/", "invalid_url"),
        ("http://a.test:8080/", "port_refused"),
        ("http://2130706433/", "non_canonical_ip"),
        ("http://127.0.0.1/", "address_refused"),
        ("", "invalid_url"),
    ],
)
def test_refused_url_opens_no_socket(spy, bad, reason):
    resolver = Resolver()
    error = fail(make_fetcher([80, 443], resolver=resolver), bad)
    assert error.reason == reason
    assert resolver.calls == []
    assert spy.connects == []


def test_socket_spy_sees_no_connect_for_refused_hosts(spy, serve):
    server = serve(html())
    resolver = Resolver(["10.0.0.5"])
    fetcher = make_fetcher([server.port], resolver=resolver)
    assert fail(fetcher, url(server, host="private.test")).reason == "address_refused"
    assert fail(fetcher, f"http://169.254.169.254:{server.port}/").reason == "address_refused"
    assert fail(fetcher, f"http://[::1]:{server.port}/").reason == "address_refused"
    assert spy.connects == []


# G4


def test_mixed_answer_refused(spy, serve):
    server = serve(html())
    resolver = Resolver(["127.0.0.1", "10.0.0.5"])
    assert fail(make_fetcher([server.port], resolver=resolver), url(server)).reason == "address_refused"
    assert spy.connects == []
    assert server.connection_count == 0
    # the refusal comes from the address check, not from the order of the answers
    resolver = Resolver(["10.0.0.5", "127.0.0.1"])
    assert fail(make_fetcher([server.port], resolver=resolver), url(server)).reason == "address_refused"
    assert spy.connects == []


def test_resolves_once_and_connects_to_checked_address(spy, serve):
    server = serve(html())
    resolver = Resolver(["127.0.0.1"], ["10.0.0.5"], ["10.0.0.5"])  # a second answer would be a private address
    result = make_fetcher([server.port], resolver=resolver).fetch(url(server))
    assert result.body == HTML
    assert len(resolver.calls) == 1
    assert spy.connects == [("127.0.0.1", server.port)]


def test_each_hop_resolves_once(spy, serve):
    last = serve(html())
    first = serve(Redirect(url(last, "/b", host="b.test")))
    resolver = Resolver()
    make_fetcher([first.port, last.port], resolver=resolver).fetch(url(first))
    assert resolver.calls == [("a.test", first.port), ("b.test", last.port)]


def test_empty_address_check_answer_is_refused(serve):
    server = serve(html())
    assert fail(make_fetcher([server.port], address_check=check_all_addresses), url(server)).reason == (
        "address_refused"
    )


def test_a_check_that_raises_anything_refuses(serve):
    server = serve(html())

    def broken(addresses):
        raise RuntimeError(MARKER)

    assert fail(make_fetcher([server.port], address_check=broken), url(server)).reason == "address_refused"
    assert server.connection_count == 0


# G5


def test_redirect_followed_once(serve):
    last = serve(html())
    first = serve(Redirect(f"http://b.test:{last.port}/final?x=1"))
    result = make_fetcher([first.port, last.port]).fetch(url(first))
    assert result.body == HTML
    assert result.final_url == f"http://b.test:{last.port}/final?x=1"
    assert result.redirects == 1
    assert last.requests[0].path == "/final?x=1"
    assert last.requests[0].headers["host"] == f"b.test:{last.port}"


def test_relative_and_non_ascii_location_followed(serve):
    moved = "/ok/\u00e9t\u00e9?a=b%20c".encode()  # raw UTF-8 bytes in the header, as some servers send
    server = serve(
        lambda request: html()
        if request.path.startswith("/ok")
        else Raw(b"HTTP/1.1 302 Found\r\nLocation: " + moved + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    )
    result = make_fetcher([server.port]).fetch(url(server, "/start"))
    assert result.final_url == url(server, "/ok/%C3%A9t%C3%A9?a=b%20c")
    assert server.requests[1].path == "/ok/%C3%A9t%C3%A9?a=b%20c"


@pytest.mark.parametrize(
    "location,reason",
    [
        ("http://10.0.0.5:{port}/", "address_refused"),
        ("http://private.test:{port}/", "address_refused"),
        ("http://169.254.169.254:{port}/latest/meta-data/", "address_refused"),
        ("http://[::ffff:127.0.0.1]:{port}/", "address_refused"),
        ("http://2130706433:{port}/", "non_canonical_ip"),
        ("file:///etc/passwd", "scheme_refused"),
        ("gopher://a.test/", "scheme_refused"),
        ("http://a.test:8080/", "port_refused"),
        ("http://u@a.test:{port}/", "invalid_url"),
    ],
)
def test_redirect_target_is_checked_again(spy, serve, location, reason):
    server = serve(lambda request: Redirect(location.replace("{port}", str(server.port))))
    resolver = Resolver()
    fetcher = make_fetcher(
        [server.port], resolver=lambda host, port, **k: resolver(host, port, **k) if host != "private.test" else Resolver(["10.0.0.5"])(host, port)
    )
    assert fail(fetcher, url(server)).reason == reason
    assert spy.connects == [("127.0.0.1", server.port)]  # only the first hop connected
    assert server.connection_count == 1


def test_redirect_to_private_host_refused(spy, serve):
    server = serve(lambda request: Redirect(f"http://10.0.0.5:{server.port}/"))
    assert fail(make_fetcher([server.port]), url(server)).reason == "address_refused"
    assert ("10.0.0.5", server.port) not in spy.connects


def test_redirect_to_metadata_literal_refused(spy, serve):
    server = serve(lambda request: Redirect(f"http://169.254.169.254:{server.port}/"))
    assert fail(make_fetcher([server.port]), url(server)).reason == "address_refused"
    assert all(c[0] != "169.254.169.254" for c in spy.connects)


def test_redirect_to_file_scheme_refused(spy, serve):
    server = serve(Redirect("file:///etc/passwd"))
    assert fail(make_fetcher([server.port]), url(server)).reason == "scheme_refused"
    assert len(spy.connects) == 1


@pytest.mark.parametrize("location", [None, "", "http://b.test/ x", "http://b.test/\\x"])
def test_missing_or_invalid_location_is_invalid_url(serve, location):
    headers = () if location is None else (("Location", location),)
    server = serve(Respond(302, headers))
    assert fail(make_fetcher([server.port]), url(server)).reason == "invalid_url"


def test_three_redirects_followed(serve):
    server = serve(
        lambda request: html() if request.path == "/3" else Redirect(f"/{int(request.path.strip('/') or 0) + 1}")
    )
    result = make_fetcher([server.port]).fetch(url(server, "/0"))
    assert result.body == HTML
    assert result.redirects == 3
    assert [r.path for r in server.requests] == ["/0", "/1", "/2", "/3"]


def test_fourth_redirect_refused(serve):
    server = serve(lambda request: Redirect(f"/{int(request.path.strip('/') or 0) + 1}"))
    error = fail(make_fetcher([server.port]), url(server, "/0"))
    assert error.reason == "too_many_redirects"
    assert [r.path for r in server.requests] == ["/0", "/1", "/2", "/3"]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_every_redirect_status_is_followed(serve, status):
    server = serve(lambda request: html() if request.path == "/b" else Redirect("/b", status))
    assert make_fetcher([server.port]).fetch(url(server, "/a")).redirects == 1


# G6


def test_body_at_cap_accepted(serve):
    server = serve(html(b"a" * CAP))
    assert len(make_fetcher([server.port]).fetch(url(server)).body) == CAP


def test_body_one_byte_over_cap_refused(serve):
    server = serve(html(b"a" * (CAP + 1), chunked=True))  # chunked: no declared length to refuse early
    error = fail(make_fetcher([server.port]), url(server))
    assert error.reason == "too_large"


def test_cap_can_be_overridden_per_call(serve):
    server = serve(html(b"a" * 50))
    fetcher = make_fetcher([server.port])
    assert len(fetcher.fetch(url(server), max_body_bytes=50).body) == 50
    assert fail(fetcher, url(server), max_body_bytes=49).reason == "too_large"


def test_declared_length_over_cap_refused_early(serve):
    # the server declares a huge body, sends nothing and hangs: only an early refusal returns quickly
    server = serve(Raw(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 99999999\r\n\r\n"))
    started = time.monotonic()
    assert fail(make_fetcher([server.port]), url(server)).reason == "too_large"
    assert time.monotonic() - started < 0.8


def test_endless_stream_stopped_at_cap(serve):
    server = serve(Endless())
    started = time.monotonic()
    assert fail(make_fetcher([server.port]), url(server)).reason == "too_large"
    assert time.monotonic() - started < 2.0


def test_content_length_that_understates_does_not_overflow_the_cap(serve):
    server = serve(Raw(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 5\r\nConnection: close\r\n\r\n"
                       + b"a" * 5000))
    assert make_fetcher([server.port]).fetch(url(server)).body == b"aaaaa"


def test_gzip_bomb_refused(serve):
    bomb = gziplib.compress(b"\0" * 5_000_000)
    assert len(bomb) < 10_000  # under the cap on the wire, far over it once decoded
    server = serve(Respond(200, HTML_HEADERS + (("Content-Encoding", "gzip"),), bomb))
    assert fail(make_fetcher([server.port]), url(server), max_body_bytes=10_000).reason == "too_large"


def gzip_response(body: bytes) -> Respond:
    return Respond(200, HTML_HEADERS + (("Content-Encoding", "gzip"),), gziplib.compress(body))


def test_incompressible_gzip_at_decoded_cap_accepted_and_one_over_refused(serve):
    # the cap is on the decoded body: the wire size of an incompressible body is a little over it
    exact = random.Random(7).randbytes(CAP)
    assert len(gziplib.compress(exact)) > CAP
    server = serve(gzip_response(exact))
    assert make_fetcher([server.port]).fetch(url(server)).body == exact
    over = serve(gzip_response(random.Random(8).randbytes(CAP + 1)))
    assert fail(make_fetcher([over.port]), url(over)).reason == "too_large"


def test_compressible_gzip_decoded_boundary(serve):
    server = serve(gzip_response(b"a" * CAP))
    assert len(make_fetcher([server.port]).fetch(url(server)).body) == CAP
    over = serve(gzip_response(b"a" * (CAP + 1)))
    assert fail(make_fetcher([over.port]), url(over)).reason == "too_large"


def gzip_with_name(name_length: int) -> bytes:
    """A valid gzip stream of an empty body whose header carries a file name of `name_length` bytes."""
    packed = bytearray(gziplib.compress(b""))
    packed[3] = 0x08
    return bytes(packed[:10]) + b"n" * name_length + b"\0" + bytes(packed[10:])


def test_encoded_wire_bytes_bounded_by_cap_plus_margin(serve):
    margin = fetch_module._WIRE_MARGIN
    headers = HTML_HEADERS + (("Content-Encoding", "gzip"),)
    # decoded size 0, wire size right at cap + margin: accepted; one byte over: refused (declared or streamed)
    exact = gzip_with_name(CAP + margin - len(gzip_with_name(0)))
    assert len(exact) == CAP + margin
    for chunked in (False, True):
        server = serve(Respond(200, headers, exact, chunked=chunked))
        assert make_fetcher([server.port]).fetch(url(server)).body == b""
        over = serve(Respond(200, headers, gzip_with_name(CAP + margin - len(gzip_with_name(0)) + 1), chunked=chunked))
        assert fail(make_fetcher([over.port]), url(over)).reason == "too_large"


def test_endless_response_head_refused_as_too_large_quickly(serve):
    server = serve(EndlessHead())
    fetcher = make_fetcher([server.port], limits=make_limits(deadline_s=5.0, read_timeout_s=5.0))
    started = time.monotonic()
    assert fail(fetcher, url(server)).reason == "too_large"
    assert time.monotonic() - started < 1.0


def test_chunked_wins_over_content_length(serve):
    both = (("Content-Length", "5"),)
    server = serve(Respond(200, HTML_HEADERS + both, b"a" * 500, chunked=True))
    assert len(make_fetcher([server.port]).fetch(url(server)).body) == 500
    over = serve(Respond(200, HTML_HEADERS + both, b"a" * (CAP + 1), chunked=True))
    assert fail(make_fetcher([over.port]), url(over)).reason == "too_large"
    # a declared length over the cap is advisory when the body is chunked
    big = serve(Respond(200, HTML_HEADERS + (("Content-Length", "5000"),), b"a" * 100, chunked=True))
    assert len(make_fetcher([big.port]).fetch(url(big)).body) == 100


def test_truncated_or_corrupt_gzip_is_encoding(serve):
    packed = gziplib.compress(HTML)
    for body in (packed[:-8], b"not gzip at all"):
        server = serve(Respond(200, HTML_HEADERS + (("Content-Encoding", "gzip"),), body))
        assert fail(make_fetcher([server.port]), url(server)).reason == "encoding"


@pytest.mark.parametrize("encoding", ["br", "compress", "zstd", "gzip, br", "gzip, gzip"])
def test_unknown_encoding_refused(serve, encoding):
    server = serve(Respond(200, HTML_HEADERS + (("Content-Encoding", encoding),), HTML))
    assert fail(make_fetcher([server.port]), url(server)).reason == "encoding"


def test_identity_and_x_gzip_accepted(serve):
    server = serve(Respond(200, HTML_HEADERS + (("Content-Encoding", "identity"),), HTML))
    assert make_fetcher([server.port]).fetch(url(server)).body == HTML
    server = serve(Respond(200, HTML_HEADERS + (("Content-Encoding", "x-gzip"),), gziplib.compress(HTML)))
    assert make_fetcher([server.port]).fetch(url(server)).body == HTML


def test_head_over_cap_refused(serve):
    server = serve(BigHead(size=70_048))
    assert fail(make_fetcher([server.port]), url(server)).reason == "too_large"


def test_head_at_cap_accepted_and_one_over_refused(serve):
    ok = serve(BigHead(size=65_536, body=b""))
    over = serve(BigHead(size=65_537, body=b""))
    assert make_fetcher([ok.port]).fetch(url(ok)).body == b""
    assert fail(make_fetcher([over.port]), url(over)).reason == "too_large"


def test_interim_responses_count_toward_the_head_cap(serve):
    server = serve(Raw(b"HTTP/1.1 100 Continue\r\n\r\n" * 4000))
    assert fail(make_fetcher([server.port]), url(server)).reason == "too_large"


def test_malformed_response_is_http_status(serve):
    server = serve(Raw(b"this is not http\r\n\r\n"))
    assert fail(make_fetcher([server.port]), url(server)).reason == "http_status"


# content types


@pytest.mark.parametrize("content_type", ["text/html", "text/html; charset=iso-8859-1", "APPLICATION/XHTML+XML"])
def test_html_types_accepted(serve, content_type):
    server = serve(Respond(200, (("Content-Type", content_type),), HTML))
    assert make_fetcher([server.port]).fetch(url(server), kind="html").body == HTML


@pytest.mark.parametrize("content_type", [None, "application/json", "application/pdf", "text/plain", "image/png"])
def test_html_other_types_refused(serve, content_type):
    headers = () if content_type is None else (("Content-Type", content_type),)
    server = serve(Respond(200, headers, HTML))
    assert fail(make_fetcher([server.port]), url(server), kind="html").reason == "content_type"


def test_pdf_types(serve):
    pdf = b"%PDF-1.4 invented"
    ok = serve(Respond(200, (("Content-Type", "application/pdf"),), b"anything"))
    octet = serve(Respond(200, (("Content-Type", "application/octet-stream"),), pdf))
    bad_octet = serve(Respond(200, (("Content-Type", "application/octet-stream"),), b"<html></html>"))
    html_page = serve(html())
    assert make_fetcher([ok.port]).fetch(url(ok), kind="pdf").body == b"anything"
    assert make_fetcher([octet.port]).fetch(url(octet), kind="pdf").body == pdf
    assert fail(make_fetcher([bad_octet.port]), url(bad_octet), kind="pdf").reason == "content_type"
    assert fail(make_fetcher([html_page.port]), url(html_page), kind="pdf").reason == "content_type"


def test_content_type_checked_before_reading_the_body(serve):
    server = serve(Endless(content_type="application/json"))
    started = time.monotonic()
    assert fail(make_fetcher([server.port]), url(server), kind="html").reason == "content_type"
    assert time.monotonic() - started < 1.0


# G7


def test_trickling_body_stops_at_deadline(serve):
    server = serve(TrickleBody())
    fetcher = make_fetcher([server.port], limits=make_limits(deadline_s=0.6, read_timeout_s=5.0, max_body_bytes=10**7))
    started = time.monotonic()
    assert fail(fetcher, url(server)).reason == "deadline"
    assert 0.5 < time.monotonic() - started < 0.6 + 0.5


def test_trickling_headers_stop_at_deadline(serve):
    server = serve(TrickleHeaders())
    fetcher = make_fetcher([server.port], limits=make_limits(deadline_s=0.6, read_timeout_s=5.0))
    started = time.monotonic()
    assert fail(fetcher, url(server)).reason == "deadline"
    assert time.monotonic() - started < 0.6 + 0.5


def test_hanging_server_times_out(serve):
    server = serve(Hang())
    fetcher = make_fetcher([server.port], limits=make_limits(deadline_s=5.0, read_timeout_s=0.3))
    started = time.monotonic()
    assert fail(fetcher, url(server)).reason == "timeout"
    assert time.monotonic() - started < 1.0


def test_hanging_server_returns_deadline_when_read_timeout_is_longer(serve):
    server = serve(Hang())
    fetcher = make_fetcher([server.port], limits=make_limits(deadline_s=0.5, read_timeout_s=5.0))
    started = time.monotonic()
    assert fail(fetcher, url(server)).reason == "deadline"
    assert 0.4 < time.monotonic() - started < 1.0


def test_slow_resolver_stops_at_deadline():
    release = threading.Event()

    def slow(host, port, *args, **kwargs):
        release.wait(10)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    fetcher = make_fetcher([80], resolver=slow, limits=make_limits(deadline_s=0.5))
    started = time.monotonic()
    try:
        assert fail(fetcher, "http://a.test/").reason == "deadline"
        assert time.monotonic() - started < 0.5 + 0.5
    finally:
        release.set()


def test_slow_redirect_chain_shares_one_deadline(serve):
    def slow_redirect(request):
        time.sleep(0.3)
        return Redirect(f"/{int(request.path.strip('/') or 0) + 1}")

    server = serve(slow_redirect)
    fetcher = make_fetcher([server.port], limits=make_limits(deadline_s=0.8))
    started = time.monotonic()
    error = fail(fetcher, url(server, "/0"))
    elapsed = time.monotonic() - started
    assert error.reason == "deadline"
    assert elapsed < 0.8 + 0.5
    assert len(server.requests) < 4  # three hops of 0.3 s each could not fit one 0.8 s deadline


# no proxy


def test_no_proxy_from_environment(serve, monkeypatch):
    proxy = serve(Respond(200, HTML_HEADERS, b"from the proxy"))
    target = serve(html())
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.port}")
    monkeypatch.setenv("NO_PROXY", "")
    result = make_fetcher([target.port]).fetch(url(target))
    assert result.body == HTML
    assert proxy.connection_count == 0
    assert len(target.requests) == 1
    assert target.requests[0].path == "/"  # origin-form: not an absolute-URI proxy request


# G16


def collect_records(caplog):
    return [(r.getMessage(), str(r.args), r.exc_text or "") for r in caplog.records]


def test_fetcher_emits_no_log_records(serve, caplog):
    assert "logging" not in inspect.getsource(fetch_module).replace("no logging", "")
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    ok = serve(html(MARKER.encode() + b"<p>" + MARKER.encode()))
    bad = serve(Respond(500, (("X-Secret", MARKER),), MARKER.encode()))
    redirect = serve(Redirect(f"http://private.test:{ok.port}/?token={MARKER}"))
    fetcher = make_fetcher([ok.port, bad.port, redirect.port], resolver=lambda h, p, **k: Resolver(["127.0.0.1"] if h != "private.test" else ["10.0.0.5"])(h, p))
    fetcher.fetch(url(ok, f"/?token={MARKER}"))
    for target in (url(bad, f"/?token={MARKER}"), url(redirect), "ftp://a.test/?token=" + MARKER):
        fail(fetcher, target)
    assert caplog.records == []


def test_error_text_carries_reason_only(serve):
    server = serve(Respond(404, (("X-Secret", MARKER), ("Content-Type", "text/html")), MARKER.encode()))
    redirect = serve(Redirect(f"http://u@a.test/?token={MARKER}"))
    for target, kwargs in (
        (url(server, f"/?token={MARKER}"), {}),
        (url(redirect, f"/?token={MARKER}"), {}),
        (f"ftp://a.test/?token={MARKER}", {}),
        (url(server, f"/?token={MARKER}"), {"kind": "pdf"}),
    ):
        error = fail(make_fetcher([server.port, redirect.port]), target, **kwargs)
        for text in (str(error), repr(error), str(error.args), error.reason):
            assert MARKER not in text
        assert error.__context__ is None
        assert error.__suppress_context__ or error.__cause__ is None
    assert str(fail(make_fetcher([server.port]), url(server))) == "http_status status=404"
    junk = serve(Raw(MARKER.encode() + b" is not http\r\n\r\n"))  # h11's own error text would quote this
    error = fail(make_fetcher([junk.port]), url(junk))
    assert str(error) == "http_status"
    assert error.__context__ is None and error.__cause__ is None


def test_fetch_failed_text_shape():
    assert str(FetchFailed("deadline")) == "deadline"
    assert str(FetchFailed("http_status", 503)) == "http_status status=503"
    assert FetchFailed("timeout").http_status is None


def test_every_failure_is_a_reason_class_of_the_contract(serve):
    allowed = set(ReasonClass.__args__)
    server = serve(Respond(500))
    for target in ("ftp://a.test/", "http://a.test:1/", url(server), "http://127.0.0.1/"):
        assert fail(make_fetcher([server.port]), target).reason in allowed


def test_malformed_resolver_answer_is_refused_and_interrupts_pass_through(serve):
    server = serve(html())

    def boom(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", None)]

    assert fail(make_fetcher([server.port], resolver=boom), url(server)).reason == "address_refused"

    def explode(addresses):
        raise KeyboardInterrupt  # not an Exception: must not be swallowed into a reason

    fetcher = make_fetcher([server.port], address_check=explode)
    with pytest.raises(KeyboardInterrupt):
        fetcher.fetch(url(server))


def test_unsafe_tls_context_is_refused():
    import ssl

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with pytest.raises(ValueError):
        Fetcher(make_limits(), ssl_context=context, user_agent="x")
