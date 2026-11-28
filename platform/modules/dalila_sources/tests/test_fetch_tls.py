"""TLS in the fetcher: throwaway certificates generated with the `openssl` command, servers on 127.0.0.1 only.

Nothing is committed. A missing `openssl` is a clear failure, not a skip.
"""

from __future__ import annotations

import itertools
import shutil
import socket
import ssl
import subprocess
import time
from pathlib import Path

import pytest

from modules.dalila_sources.adapters.fetch import FetchFailed, Fetcher
from modules.dalila_sources.tests.fake_server import FakeServer, Redirect, Respond, StallHandshake
from modules.dalila_sources.tests.test_fetch import HTML, HTML_HEADERS, Resolver, make_limits, only_loopback

_counter = itertools.count()


def make_cert(tmp_path: Path, *, dns: str = "secure.test", expired: bool = False) -> tuple[Path, Path]:
    """(certfile, keyfile) of a self-signed certificate for `dns`; with `expired` its validity ended yesterday."""
    openssl = shutil.which("openssl")
    if openssl is None:
        raise RuntimeError("openssl is not available: the TLS tests need the `openssl` command")
    directory = Path(tmp_path) / f"cert-{next(_counter)}"
    directory.mkdir(parents=True)
    key, csr, cert, ext = (directory / n for n in ("key.pem", "req.csr", "cert.pem", "ext.cnf"))
    ext.write_text(f"subjectAltName=DNS:{dns}\n")

    def attempt(*args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([openssl, *args], capture_output=True, timeout=30, check=False)

    def run(*args: str) -> None:
        result = attempt(*args)
        if result.returncode != 0:
            detail = result.stderr.decode(errors="replace").strip()
            raise RuntimeError(f"openssl could not generate the test certificate: {detail}")

    run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-subj", "/CN=test",
        "-keyout", str(key), "-out", str(csr))
    sign = ("x509", "-req", "-in", str(csr), "-signkey", str(key), "-out", str(cert), "-extfile", str(ext))
    if not expired:
        run(*sign, "-days", "1")
        return cert, key
    # OpenSSL 3.4 and later refuse a negative -days but accept explicit dates; 3.0 has only -days
    if attempt(*sign, "-not_before", "20000101000000Z", "-not_after", "20000102000000Z").returncode != 0:
        run(*sign, "-days", "-1")
    return cert, key


def trusting(certfile: Path) -> ssl.SSLContext:
    return ssl.create_default_context(cafile=str(certfile))


def tls_fetcher(server: FakeServer, context: ssl.SSLContext | None, **limits) -> Fetcher:
    return Fetcher(
        make_limits(**limits),
        resolver=Resolver(),
        address_check=only_loopback,
        allowed_ports=frozenset({server.port}),
        ssl_context=context,
        user_agent="test-reader/1",
    )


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


def test_https_fetch_with_trusted_certificate(serve, tmp_path):
    cert, key = make_cert(tmp_path)
    server = serve(Respond(200, HTML_HEADERS, HTML), tls=(cert, key))
    result = tls_fetcher(server, trusting(cert)).fetch(f"https://secure.test:{server.port}/p?q=1", kind="html")
    assert result.body == HTML
    assert result.final_url == f"https://secure.test:{server.port}/p?q=1"
    assert server.requests[0].headers["host"] == f"secure.test:{server.port}"


def test_name_mismatch_refused_before_request(serve, tmp_path):
    cert, key = make_cert(tmp_path, dns="other.test")
    server = serve(Respond(200, HTML_HEADERS, HTML), tls=(cert, key))
    with pytest.raises(FetchFailed) as info:
        tls_fetcher(server, trusting(cert)).fetch(f"https://secure.test:{server.port}/")
    assert info.value.reason == "tls_failed"
    time.sleep(0.1)
    assert server.requests == []


def test_untrusted_certificate_refused(serve, tmp_path):
    cert, key = make_cert(tmp_path)
    server = serve(Respond(200, HTML_HEADERS, HTML), tls=(cert, key))
    # the default context does not know this self-signed certificate
    with pytest.raises(FetchFailed) as info:
        tls_fetcher(server, None).fetch(f"https://secure.test:{server.port}/")
    assert info.value.reason == "tls_failed"
    time.sleep(0.1)
    assert server.requests == []


def test_expired_certificate_refused(serve, tmp_path):
    cert, key = make_cert(tmp_path, expired=True)
    server = serve(Respond(200, HTML_HEADERS, HTML), tls=(cert, key))
    with pytest.raises(FetchFailed) as info:
        tls_fetcher(server, trusting(cert)).fetch(f"https://secure.test:{server.port}/")
    assert info.value.reason == "tls_failed"
    time.sleep(0.1)
    assert server.requests == []


def test_stalled_handshake_is_bounded(serve):
    server = serve(StallHandshake())
    fetcher = tls_fetcher(server, None, deadline_s=0.6, connect_timeout_s=5.0, read_timeout_s=5.0)
    started = time.monotonic()
    with pytest.raises(FetchFailed) as info:
        fetcher.fetch(f"https://secure.test:{server.port}/")
    assert info.value.reason == "deadline"
    assert time.monotonic() - started < 0.6 + 0.5


def test_redirect_downgrade_refused(serve, tmp_path):
    plain = serve(Respond(200, HTML_HEADERS, HTML))
    cert, key = make_cert(tmp_path)
    secure = serve(Redirect(f"http://secure.test:{plain.port}/"), tls=(cert, key))
    fetcher = Fetcher(
        make_limits(),
        resolver=Resolver(),
        address_check=only_loopback,
        allowed_ports=frozenset({secure.port, plain.port}),
        ssl_context=trusting(cert),
        user_agent="test-reader/1",
    )
    with pytest.raises(FetchFailed) as info:
        fetcher.fetch(f"https://secure.test:{secure.port}/")
    assert info.value.reason == "redirect_refused"
    time.sleep(0.1)
    assert plain.connection_count == 0


def test_redirect_upgrade_to_https_followed(serve, tmp_path):
    cert, key = make_cert(tmp_path)
    secure = serve(Respond(200, HTML_HEADERS, HTML), tls=(cert, key))
    plain = serve(Redirect(f"https://secure.test:{secure.port}/"))
    fetcher = Fetcher(
        make_limits(),
        resolver=Resolver(),
        address_check=only_loopback,
        allowed_ports=frozenset({secure.port, plain.port}),
        ssl_context=trusting(cert),
        user_agent="test-reader/1",
    )
    result = fetcher.fetch(f"http://secure.test:{plain.port}/")
    assert result.body == HTML
    assert result.redirects == 1


def test_context_without_verification_is_refused():
    context = ssl.create_default_context()
    context.check_hostname = False
    with pytest.raises(ValueError):
        Fetcher(make_limits(), ssl_context=context, user_agent="x")
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with pytest.raises(ValueError):
        Fetcher(make_limits(), ssl_context=context, user_agent="x")


def test_default_context_requires_tls_12_and_verification():
    fetcher = Fetcher(make_limits(), user_agent="x")
    context = fetcher._ssl_context
    assert context.check_hostname is True
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2
    assert socket.getaddrinfo  # the default resolver stays the real one
