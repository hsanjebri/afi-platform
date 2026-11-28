"""A bounded GET client for the configured public sources.

Built on `socket`, `ssl`, `selectors` and `h11` (a state machine: no I/O, no logging). Per hop: the URL is checked
(`check_url`), the host is resolved exactly once, every answer goes through the address check (one refused answer
refuses the hop) and the socket connects only to an address from that checked answer. TLS verifies the certificate
and the host name. Redirects are followed by hand, a bounded number of times, each target checked from scratch.
Sizes are capped while reading (head, body before and after decoding). One deadline covers the whole fetch (name
resolution, every connect, TLS, every hop, the body) through a watchdog that shuts the socket down, plus a check
before every wait. No proxy or environment variable is read, no connection is reused, nothing is logged.

Errors are `FetchFailed` with a reason class and an optional HTTP status: never fetched content, a header value or
a URL.
"""

from __future__ import annotations

import re
import selectors
import socket
import ssl
import threading
import time
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import h11

from modules.dalila_sources.adapters.address import AddressRefused, Target, check_all_addresses, check_url
from modules.dalila_sources.contract import ReasonClass

Kind = Literal["html", "pdf"]

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
PDF_TYPE = "application/pdf"
OCTET_STREAM = "application/octet-stream"
PDF_MAGIC = b"%PDF-"

_BLANK_LINE = re.compile(rb"\n\r?\n")  # the same terminator h11 looks for
_RECV_SIZE = 65_536
# The cap applies to the decoded body. For an encoded body the wire bytes get this fixed margin on top of the cap
# (gzip framing and incompressible data cost a few bytes); it only stops a server that never ends.
_WIRE_MARGIN = 1024
_ENCODINGS = {"identity": None, "gzip": "gzip", "x-gzip": "gzip", "deflate": "deflate"}
_ACCEPT = {
    "html": "text/html, application/xhtml+xml;q=0.9",
    "pdf": "application/pdf, application/octet-stream;q=0.5",
    None: "*/*",
}
_QUOTE_SAFE = "/%:@!$&'()*+,;=-._~"


class FetchFailed(Exception):
    """A fetch failed. ``str()`` is ``"reason"`` or ``"reason status=N"`` and nothing else."""

    def __init__(self, reason: ReasonClass, http_status: int | None = None) -> None:
        super().__init__(reason)
        self.reason: ReasonClass = reason
        self.http_status = http_status

    def __str__(self) -> str:
        return self.reason if self.http_status is None else f"{self.reason} status={self.http_status}"

    def __repr__(self) -> str:
        return f"FetchFailed({str(self)!r})"


@dataclass(frozen=True)
class Limits:
    connect_timeout_s: float
    read_timeout_s: float
    deadline_s: float
    max_redirects: int
    max_head_bytes: int
    max_body_bytes: int


@dataclass(frozen=True)
class Fetched:
    """A successful fetch. ``body`` is after transfer and content decoding; ``bytes_read`` counts the body bytes
    received on the wire for the final response (before content decoding)."""

    body: bytes
    content_type: str | None
    final_url: str
    bytes_read: int
    status: int = 200
    redirects: int = 0
    duration_ms: int = 0


def _create_socket(family: int) -> socket.socket:
    return socket.socket(family, socket.SOCK_STREAM)


class _Budget:
    """The one deadline of a fetch, its watchdog and every wait."""

    def __init__(self, deadline_s: float, read_s: float) -> None:
        self.deadline = time.monotonic() + deadline_s
        self.read_s = read_s
        self.fired = threading.Event()
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._timer = threading.Timer(max(0.0, deadline_s), self._fire)
        self._timer.daemon = True
        self._timer.start()

    def _fire(self) -> None:
        self.fired.set()
        with self._lock:
            target = self._sock
        self._shutdown(target)

    @staticmethod
    def _shutdown(target: socket.socket | None) -> None:
        if target is None:
            return
        try:
            # the plain socket method: SSLSocket.shutdown would reset its TLS state under the reader
            socket.socket.shutdown(target, socket.SHUT_RDWR)
        except (OSError, ValueError):
            pass

    def attach(self, sock: socket.socket | None) -> None:
        with self._lock:
            self._sock = sock
        if sock is not None and self.fired.is_set():
            self._shutdown(sock)

    def cancel(self) -> None:
        self._timer.cancel()

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def expired(self) -> bool:
        return self.fired.is_set() or time.monotonic() >= self.deadline

    def check(self) -> None:
        if self.expired():
            raise FetchFailed("deadline")

    def wait(self, sock: socket.socket, events: int, limit: float) -> None:
        """Wait until the socket is ready; `deadline` past the deadline, `timeout` past `limit`."""
        self.check()
        with selectors.DefaultSelector() as selector:
            selector.register(sock, events)
            ready = selector.select(max(0.0, min(limit, self.remaining())))
        if self.expired():
            raise FetchFailed("deadline")
        if not ready:
            raise FetchFailed("timeout")


class _Conn:
    """One non-blocking socket of one hop, driven under the shared budget."""

    def __init__(self, sock: socket.socket, budget: _Budget) -> None:
        self.sock = sock
        self.budget = budget
        self.tls = False

    def close(self) -> None:
        self.budget.attach(None)
        try:
            self.sock.close()
        except OSError:
            pass

    def retarget(self, sock: socket.socket) -> None:
        self.sock = sock
        self.tls = True
        self.budget.attach(sock)

    def send_all(self, data: bytes) -> None:
        view = memoryview(data)
        sent = 0
        while sent < len(view):
            try:
                sent += self.sock.send(view[sent:])
            except (BlockingIOError, ssl.SSLWantWriteError):
                self.budget.wait(self.sock, selectors.EVENT_WRITE, self.budget.read_s)
            except ssl.SSLWantReadError:
                self.budget.wait(self.sock, selectors.EVENT_READ, self.budget.read_s)
            except ssl.SSLError:
                raise FetchFailed("deadline" if self.budget.expired() else "tls_failed") from None
            except OSError:
                raise FetchFailed("deadline" if self.budget.expired() else "connect_failed") from None
        self.budget.check()

    def recv(self) -> bytes:
        """The next bytes; ``b""`` at end of stream. The deadline is checked before every wait."""
        while True:
            self.budget.check()
            pending = self.tls and isinstance(self.sock, ssl.SSLSocket) and self.sock.pending() > 0
            if not pending:
                self.budget.wait(self.sock, selectors.EVENT_READ, self.budget.read_s)
            try:
                data = self.sock.recv(_RECV_SIZE)
            except (BlockingIOError, ssl.SSLWantReadError):
                continue
            except ssl.SSLWantWriteError:
                self.budget.wait(self.sock, selectors.EVENT_WRITE, self.budget.read_s)
                continue
            except (ssl.SSLEOFError, ssl.SSLZeroReturnError):
                data = b""
            except ssl.SSLError:
                raise FetchFailed("deadline" if self.budget.expired() else "tls_failed") from None
            except OSError:
                raise FetchFailed("deadline" if self.budget.expired() else "connect_failed") from None
            if self.budget.fired.is_set():
                raise FetchFailed("deadline")
            return data


class _Decoder:
    """Content decoding with a hard cap on the decoded size (``zlib`` with ``max_length``)."""

    def __init__(self, encoding: str | None, cap: int) -> None:
        self._kind = encoding
        self._cap = cap
        self._produced = 0
        self._stash = b""
        self._d: zlib._Decompress | None = None
        self.seen = False

    def _make(self, first: bytes) -> zlib._Decompress:
        if self._kind == "gzip":
            return zlib.decompressobj(16 + zlib.MAX_WBITS)
        head = (first[0] << 8) | first[1]
        zlib_wrapped = (first[0] & 0x0F) == 8 and head % 31 == 0
        return zlib.decompressobj(zlib.MAX_WBITS if zlib_wrapped else -zlib.MAX_WBITS)

    def feed(self, data: bytes) -> bytes:
        if self._kind is None:
            self._produced += len(data)
            if self._produced > self._cap:
                raise FetchFailed("too_large")
            return data
        if data:
            self.seen = True
        if self._d is None:
            self._stash += data
            if self._kind == "deflate" and len(self._stash) < 2:
                return b""
            if not self._stash:
                return b""
            self._d = self._make(self._stash)
            data, self._stash = self._stash, b""
        out: list[bytes] = []
        pending = data
        while pending and not self._d.eof:
            room = self._cap - self._produced + 1
            try:
                chunk = self._d.decompress(pending, room)
            except zlib.error:
                raise FetchFailed("encoding") from None
            self._produced += len(chunk)
            if self._produced > self._cap:
                raise FetchFailed("too_large")
            out.append(chunk)
            tail = self._d.unconsumed_tail
            if not chunk and tail == pending:
                break
            pending = tail
        return b"".join(out)

    def finish(self) -> None:
        if self._kind is not None and self.seen and (self._d is None or not self._d.eof):
            raise FetchFailed("encoding")


def _media_type(value: str | None) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def _host_header(target: Target) -> str:
    shown = f"[{target.host}]" if ":" in target.host else target.host
    default = 443 if target.scheme == "https" else 80
    return shown if target.port == default else f"{shown}:{target.port}"


def _next_url(base: str, location: bytes) -> str:
    """The redirect target as an absolute URL: percent-encoded path and query, host left for ``check_url``."""
    try:
        text = location.decode("utf-8")
    except UnicodeDecodeError:
        raise FetchFailed("invalid_url") from None
    if not text or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F or ch == "\\" for ch in text):
        raise FetchFailed("invalid_url")
    try:
        parts = urlsplit(urljoin(base, text))
    except ValueError:
        raise FetchFailed("invalid_url") from None
    return urlunsplit(
        (parts.scheme, parts.netloc, quote(parts.path, safe=_QUOTE_SAFE), quote(parts.query, safe=_QUOTE_SAFE + "?"), "")
    )


class Fetcher:
    """GET one URL under the limits. The resolver and the address check are injectable; the production defaults are
    ``socket.getaddrinfo`` and ``check_all_addresses`` and the tests alone replace them."""

    def __init__(
        self,
        limits: Limits,
        *,
        resolver: Callable[..., Iterable[tuple]] = socket.getaddrinfo,
        address_check: Callable[[Iterable[str]], None] = check_all_addresses,
        allowed_ports: frozenset[int] = frozenset({80, 443}),
        ssl_context: ssl.SSLContext | None = None,
        user_agent: str,
    ) -> None:
        if ssl_context is not None and (not ssl_context.check_hostname or ssl_context.verify_mode != ssl.CERT_REQUIRED):
            raise ValueError("the TLS context must verify certificates and host names")
        if any(c in user_agent for c in ("\r", "\n", "\0")):
            raise ValueError("invalid user agent")
        if ssl_context is None:
            ssl_context = ssl.create_default_context()
            ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
        self._limits = limits
        self._resolver = resolver
        self._address_check = address_check
        self._allowed_ports = allowed_ports
        self._ssl_context = ssl_context
        self._user_agent = user_agent

    def fetch(self, url: str, *, kind: Kind | None = None, max_body_bytes: int | None = None) -> Fetched:
        """GET ``url``. ``kind`` restricts the content type (``html``: text/html, application/xhtml+xml; ``pdf``:
        application/pdf, or application/octet-stream whose body starts with ``%PDF-``); None accepts any.
        ``max_body_bytes`` overrides the body cap of the limits for this call. Raises FetchFailed only."""
        cap = self._limits.max_body_bytes if max_body_bytes is None else max_body_bytes
        started = time.monotonic()
        budget = _Budget(self._limits.deadline_s, self._limits.read_timeout_s)
        failure: FetchFailed
        try:
            return self._run(url, kind, cap, budget, started)
        except FetchFailed as exc:
            failure = exc
        except AddressRefused as exc:
            failure = FetchFailed(exc.reason)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001 - every failure is one reason class
            failure = FetchFailed("deadline" if budget.expired() else "internal")
        finally:
            budget.cancel()
        # raised outside the handlers so that no original exception stays attached to it
        failure.__cause__ = None
        failure.__context__ = None
        failure.__suppress_context__ = True
        raise failure

    # one fetch

    def _run(self, url: str, kind: Kind | None, cap: int, budget: _Budget, started: float) -> Fetched:
        current = url
        redirects = 0
        while True:
            budget.check()
            target = check_url(current, self._allowed_ports)
            addresses = self._addresses(target, budget)
            conn = self._connect(addresses, target.port, budget)
            try:
                if target.scheme == "https":
                    self._handshake(conn, target.host, budget)
                machine = h11.Connection(h11.CLIENT, max_incomplete_event_size=self._limits.max_head_bytes)
                request = h11.Request(
                    method="GET",
                    target=target.request_target,
                    headers=[
                        ("Host", _host_header(target)),
                        ("User-Agent", self._user_agent),
                        ("Accept", _ACCEPT[kind]),
                        ("Accept-Encoding", "gzip, identity"),
                        ("Connection", "close"),
                    ],
                )
                conn.send_all(machine.send(request) + machine.send(h11.EndOfMessage()))
                head, buffered = self._read_head(conn, machine)
                headers = {}
                for name, value in head.headers:
                    headers.setdefault(name, []).append(value)
                if head.status_code in REDIRECT_STATUSES:
                    if redirects >= self._limits.max_redirects:
                        raise FetchFailed("too_many_redirects", head.status_code)
                    location = headers.get(b"location")
                    if not location or len(location) != 1:
                        raise FetchFailed("invalid_url", head.status_code)
                    following = _next_url(target.url, location[0])
                    if target.scheme == "https" and urlsplit(following).scheme.lower() == "http":
                        raise FetchFailed("redirect_refused", head.status_code)
                    current = following
                    redirects += 1
                    continue
                if head.status_code != 200:
                    raise FetchFailed("http_status", head.status_code)
                content_type = None
                if headers.get(b"content-type"):
                    content_type = headers[b"content-type"][0].decode("latin-1")
                media = _media_type(content_type)
                if kind == "html" and media not in HTML_TYPES:
                    raise FetchFailed("content_type", 200)
                if kind == "pdf" and media not in (PDF_TYPE, OCTET_STREAM):
                    raise FetchFailed("content_type", 200)
                encoding = self._encoding(headers.get(b"content-encoding", []))
                declared = headers.get(b"content-length")
                wire_cap = cap if encoding is None else cap + _WIRE_MARGIN
                chunked = bool(headers.get(b"transfer-encoding"))  # then the declared length is advisory (h11 ignores it)
                if (
                    not chunked
                    and declared
                    and len(declared) == 1
                    and declared[0].isdigit()
                    and int(declared[0]) > wire_cap
                ):
                    raise FetchFailed("too_large", 200)
                body, wire = self._read_body(conn, machine, buffered, encoding, cap, wire_cap)
                if kind == "pdf" and media == OCTET_STREAM and not body.startswith(PDF_MAGIC):
                    raise FetchFailed("content_type", 200)
                return Fetched(
                    body=body,
                    content_type=content_type,
                    final_url=target.url,
                    bytes_read=wire,
                    status=200,
                    redirects=redirects,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            finally:
                conn.close()

    # steps

    def _addresses(self, target: Target, budget: _Budget) -> list[tuple[int, str]]:
        """The checked addresses of the hop. An IP literal is used unchanged (check_url already checked it);
        a name is resolved once, in a daemon thread awaited at most until the deadline."""
        if target.ip_literal is not None:
            family = socket.AF_INET6 if ":" in target.ip_literal else socket.AF_INET
            return [(family, target.ip_literal)]
        outcome: list = []
        done = threading.Event()
        resolver = self._resolver
        host, port = target.host, target.port

        def work() -> None:
            try:
                outcome.append(list(resolver(host, port, type=socket.SOCK_STREAM)))
            except BaseException:  # noqa: BLE001 - reported as a bare reason
                outcome.append(None)
            finally:
                done.set()

        threading.Thread(target=work, daemon=True).start()
        done.wait(max(0.0, budget.remaining()))
        if not done.is_set() or budget.expired():
            raise FetchFailed("deadline")
        infos = outcome[0]
        if not infos:
            raise FetchFailed("dns_failed")
        answer: list[tuple[int, str]] = []
        for info in infos:
            try:
                family, address = int(info[0]), info[4][0]
            except (IndexError, TypeError, ValueError):
                raise FetchFailed("address_refused") from None
            if family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, str):
                raise FetchFailed("address_refused")
            if (family, address) not in answer:
                answer.append((family, address))
        try:
            self._address_check([address for _, address in answer])
        except AddressRefused:
            raise FetchFailed("address_refused") from None
        except Exception:  # noqa: BLE001 - a check that fails closed
            raise FetchFailed("address_refused") from None
        return answer

    def _connect(self, addresses: list[tuple[int, str]], port: int, budget: _Budget) -> _Conn:
        last: ReasonClass = "connect_failed"
        for family, address in addresses:
            budget.check()
            try:
                sock = _create_socket(family)
            except OSError:
                continue
            conn = _Conn(sock, budget)
            try:
                sock.setblocking(False)
                budget.attach(sock)
                sockaddr = (address, port, 0, 0) if family == socket.AF_INET6 else (address, port)
                code = sock.connect_ex(sockaddr)
                if code != 0:
                    budget.wait(sock, selectors.EVENT_WRITE, self._limits.connect_timeout_s)
                    if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) != 0:
                        raise FetchFailed("connect_failed")
                return conn
            except FetchFailed as exc:
                conn.close()
                if exc.reason == "deadline":
                    raise
                last = exc.reason
            except OSError:
                conn.close()
                budget.check()
        raise FetchFailed(last)

    def _handshake(self, conn: _Conn, host: str, budget: _Budget) -> None:
        try:
            wrapped = self._ssl_context.wrap_socket(conn.sock, server_hostname=host, do_handshake_on_connect=False)
        except (ssl.SSLError, ValueError):
            raise FetchFailed("tls_failed") from None
        except OSError:
            raise FetchFailed("connect_failed") from None
        conn.retarget(wrapped)
        while True:
            budget.check()
            try:
                wrapped.do_handshake()
                return
            except ssl.SSLWantReadError:
                budget.wait(wrapped, selectors.EVENT_READ, self._limits.connect_timeout_s)
            except ssl.SSLWantWriteError:
                budget.wait(wrapped, selectors.EVENT_WRITE, self._limits.connect_timeout_s)
            except ssl.SSLError:
                raise FetchFailed("deadline" if budget.expired() else "tls_failed") from None
            except (OSError, AttributeError, ValueError):
                raise FetchFailed("deadline" if budget.expired() else "connect_failed") from None

    def _read_head(self, conn: _Conn, machine: h11.Connection) -> tuple[h11.Response, bytearray]:
        """Read heads (interim ones too), measuring them cumulatively in our own buffer before h11 sees them."""
        limit = self._limits.max_head_bytes
        buf = bytearray()
        scanned = 0
        consumed = 0
        got_bytes = False
        while True:
            match = _BLANK_LINE.search(buf, max(0, scanned - 3))
            if match:
                end = match.end()
                consumed += end
                if consumed > limit:
                    raise FetchFailed("too_large")
                machine.receive_data(bytes(buf[:end]))
                del buf[:end]
                scanned = 0
                try:
                    event = machine.next_event()
                except h11.ProtocolError:
                    raise FetchFailed("http_status") from None
                if isinstance(event, h11.InformationalResponse):
                    continue
                if isinstance(event, h11.Response):
                    return event, buf
                raise FetchFailed("http_status")
            if consumed + len(buf) > limit:
                raise FetchFailed("too_large")
            scanned = len(buf)
            data = conn.recv()
            if not data:
                raise FetchFailed("http_status" if (buf or got_bytes or consumed) else "connect_failed")
            got_bytes = True
            buf += data

    @staticmethod
    def _encoding(values: list[bytes]) -> str | None:
        names = [part.strip().lower() for value in values for part in value.decode("latin-1").split(",")]
        names = [n for n in names if n]
        if len(names) > 1 or (names and names[0] not in _ENCODINGS):
            raise FetchFailed("encoding", 200)
        return _ENCODINGS[names[0]] if names else None

    @staticmethod
    def _read_body(
        conn: _Conn, machine: h11.Connection, buffered: bytearray, encoding: str | None, cap: int, wire_cap: int
    ) -> tuple[bytes, int]:
        decoder = _Decoder(encoding, cap)
        chunks: list[bytes] = []
        wire = 0
        eof = False
        pending = bytes(buffered)
        buffered.clear()
        if pending:
            machine.receive_data(pending)
        while True:
            try:
                event = machine.next_event()
            except h11.ProtocolError:
                raise FetchFailed("http_status", 200) from None
            if event is h11.NEED_DATA:
                data = conn.recv()
                if not data:
                    if eof:
                        raise FetchFailed("http_status", 200)
                    eof = True
                machine.receive_data(data)
                continue
            if isinstance(event, h11.Data):
                wire += len(event.data)
                if wire > wire_cap:
                    raise FetchFailed("too_large", 200)
                chunks.append(decoder.feed(bytes(event.data)))
            elif isinstance(event, h11.EndOfMessage):
                decoder.finish()
                return b"".join(chunks), wire
            else:
                raise FetchFailed("http_status", 200)
