"""A small guarded HTTP/1.1 client for model providers.

Built on `socket`, `ssl`, `selectors` and `h11` (a state machine: no I/O, no logging). Every
socket operation is non-blocking and driven under the attempt's deadline, which is checked before
every wait. Plain `http` goes only to verified loopback addresses; a call that requires a local
destination goes only to addresses the injected check accepts. The socket connects to the address
that was checked, never to a second resolution. TLS is verified against the configured host name.
No redirect is followed, no proxy or environment variable is read, no connection is reused, and
nothing is logged.

Errors are `ProviderError` with a kind and an optional status: never request or response content.
"""
import ipaddress
import re
import selectors
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from types import TracebackType
from urllib.parse import urlsplit

import h11

from modules.inference.adapters.base import Budget, ErrorKind, ProviderError

_BLANK_LINE = re.compile(rb"\n\r?\n")  # the same terminator h11 looks for
_TOKEN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_FORBIDDEN_VALUE_CHARS = ("\r", "\n", "\0")
_OWN_HEADERS = frozenset({"host", "content-length", "connection", "transfer-encoding"})
_RECV_SIZE = 65_536
_ABORT_POLL_S = 0.02  # how often a waiting call looks at its abort event
MAX_KEPT_HEADER_CHARS = 64


def _kept_header(value: bytes) -> bool:
    """A response header value worth keeping: short, ASCII, no CR, LF or NUL."""
    return (len(value) <= MAX_KEPT_HEADER_CHARS and value.isascii()
            and not any(c in value for c in (b"\r", b"\n", b"\0")))


def _create_socket(family: int) -> socket.socket:
    return socket.socket(family, socket.SOCK_STREAM)


def _error(kind: ErrorKind, status: int | None = None) -> ProviderError:
    return ProviderError(kind, status)


def _is_loopback(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def _check_text(value: str) -> None:
    if any(c in value for c in _FORBIDDEN_VALUE_CHARS):
        raise _error("client")


class _Connection:
    """One socket, one deadline, one watchdog. Owns every wait."""

    def __init__(self, sock: socket.socket, deadline: float, read_s: float,
                 abort: threading.Event | None = None):
        self.sock: socket.socket = sock
        self.deadline = deadline
        self.abort = abort  # set by the backend limiter to take the slot back: ends the call as `preempted`
        self.read_s = read_s
        self.fired = threading.Event()
        self._timer: threading.Timer | None = None
        self._closed = False
        self._is_tls = False

    # watchdog

    def start_watchdog(self) -> None:
        self._cancel_timer()
        delay = max(0.0, self.deadline - time.monotonic())
        timer = threading.Timer(delay, self._fire)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _fire(self) -> None:
        self.fired.set()
        target = self.sock
        try:
            # the plain socket method: SSLSocket.shutdown would reset its TLS state under the reader
            socket.socket.shutdown(target, socket.SHUT_RDWR)
        except (OSError, ValueError):
            pass

    def retarget(self, sock: socket.socket, *, tls: bool) -> None:
        self.sock = sock
        self._is_tls = tls
        if self.fired.is_set():
            self._fire()

    def extend_deadline(self, deadline: float) -> None:
        if deadline <= self.deadline or self._closed:
            return
        self.deadline = deadline
        if not self.fired.is_set():
            self.start_watchdog()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cancel_timer()
        try:
            self.sock.close()
        except OSError:
            pass

    # waiting

    def check_deadline(self) -> None:
        if self.abort is not None and self.abort.is_set():
            raise _error("preempted")
        if self.fired.is_set() or time.monotonic() >= self.deadline:
            raise _error("deadline")

    def wait(self, events: int, limit: float) -> None:
        """Wait until the socket is ready; `deadline` past the deadline, `timeout` past `limit`."""
        self.check_deadline()
        remaining = self.deadline - time.monotonic()
        wait_s = min(limit, remaining)
        with selectors.DefaultSelector() as selector:
            selector.register(self.sock, events)
            if self.abort is None:
                ready = selector.select(wait_s)
            else:  # an Event cannot wake a selector: poll it in short slices
                end = time.monotonic() + wait_s
                ready = []
                while not ready and not self.abort.is_set():
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    ready = selector.select(min(left, _ABORT_POLL_S))
        if self.abort is not None and self.abort.is_set():
            raise _error("preempted")
        if self.fired.is_set() or time.monotonic() >= self.deadline:
            raise _error("deadline")
        if not ready:
            raise _error("timeout")

    def send_all(self, data: bytes) -> None:
        view = memoryview(data)
        sent = 0
        while sent < len(view):
            try:
                sent += self.sock.send(view[sent:])
            except (BlockingIOError, ssl.SSLWantWriteError):
                self.wait(selectors.EVENT_WRITE, self.read_s)
            except ssl.SSLWantReadError:
                self.wait(selectors.EVENT_READ, self.read_s)
            except ssl.SSLError:
                raise _error("tls") from None
            except OSError:
                raise _error("deadline" if self.fired.is_set() else "connect") from None
        self.check_deadline()

    def recv(self) -> bytes:
        """The next bytes; `b""` at end of stream. The deadline is checked before every wait."""
        while True:
            self.check_deadline()
            pending = self._is_tls and isinstance(self.sock, ssl.SSLSocket) and self.sock.pending() > 0
            if not pending:
                self.wait(selectors.EVENT_READ, self.read_s)
            try:
                data = self.sock.recv(_RECV_SIZE)
            except (BlockingIOError, ssl.SSLWantReadError):
                continue
            except ssl.SSLWantWriteError:
                self.wait(selectors.EVENT_WRITE, self.read_s)
                continue
            except (ssl.SSLEOFError, ssl.SSLZeroReturnError):
                data = b""
            except ssl.SSLError:
                raise _error("deadline" if self.fired.is_set() else "tls") from None
            except OSError:
                raise _error("deadline" if self.fired.is_set() else "connect") from None
            if self.fired.is_set():
                raise _error("deadline")
            return data


class _Response:
    def __init__(self, conn: _Connection, machine: h11.Connection, head: h11.Response, headbuf: bytearray,
                 max_head_bytes: int, max_body_bytes: int, read_headers: frozenset[str] = frozenset()):
        self._conn = conn
        self._h11 = machine
        self._headbuf = headbuf
        self._max_head = max_head_bytes
        self._max_body = max_body_bytes
        self._read_headers = frozenset(name.lower() for name in read_headers)
        self._headers: dict[str, str] = {}
        self._eof = False
        self._finished = False
        self.status: int = head.status_code
        self.content_type: str | None = None
        for name, value in head.headers:
            key = name.decode("latin-1").lower()
            if key == "content-type" and self.content_type is None:
                self.content_type = value.decode("latin-1")
            if key in self._read_headers and key not in self._headers and _kept_header(value):
                self._headers[key] = value.decode("ascii")

    def header(self, name: str) -> str | None:
        """A header named in `read_headers` on the request; None when absent, unwanted or unusable."""
        return self._headers.get(name.lower())

    def _next_event(self):
        while True:
            try:
                event = self._h11.next_event()
            except h11.ProtocolError:
                raise _error("invalid_response", self.status) from None
            if event is h11.NEED_DATA:
                if self._headbuf:
                    self._h11.receive_data(bytes(self._headbuf))
                    self._headbuf.clear()
                    continue
                data = self._conn.recv()
                if not data:
                    if self._eof:
                        raise _error("invalid_response", self.status)
                    self._eof = True
                self._h11.receive_data(data)
                continue
            return event

    def iter_bytes(self) -> Iterator[bytes]:
        total = 0
        try:
            while not self._finished:
                event = self._next_event()
                if isinstance(event, h11.Data):
                    total += len(event.data)
                    if total > self._max_body:
                        raise _error("invalid_response", self.status)
                    yield bytes(event.data)
                elif isinstance(event, h11.EndOfMessage):
                    self._finished = True
                else:
                    raise _error("invalid_response", self.status)
        except ProviderError:
            self.close()
            raise
        except GeneratorExit:
            raise
        except BaseException:
            self.close()
            raise
        self.close()

    def read(self, max_bytes: int) -> bytes:
        """The whole body; `invalid_response` if it is longer than `max_bytes` (or the client's cap)."""
        limit = min(max_bytes, self._max_body)
        chunks: list[bytes] = []
        total = 0
        for chunk in self.iter_bytes():
            total += len(chunk)
            if total > limit:
                self.close()
                raise _error("invalid_response", self.status)
            chunks.append(chunk)
        return b"".join(chunks)

    def extend_deadline(self, deadline: float) -> None:
        self._conn.extend_deadline(deadline)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()


class GuardedHttpClient:
    def __init__(self, *, is_local: Callable[[str, list[str]], bool], resolver=socket.getaddrinfo,
                 ssl_context: ssl.SSLContext | None = None, max_head_bytes: int = 65_536,
                 max_body_bytes: int = 4_194_304):
        if ssl_context is not None and (not ssl_context.check_hostname
                                        or ssl_context.verify_mode != ssl.CERT_REQUIRED):
            raise ValueError("the TLS context must verify certificates and host names")
        if ssl_context is None:
            ssl_context = ssl.create_default_context()
            ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
        self._is_local = is_local
        self._resolver = resolver
        self._ssl_context = ssl_context
        self._max_head = max_head_bytes
        self._max_body = max_body_bytes

    def post(self, url: str, headers: dict[str, str], body: bytes, budget: Budget, *,
             require_local: bool, read_headers: frozenset[str] = frozenset()) -> _Response:
        scheme, host, port, target = self._parse(url)
        header_list = self._headers(host, port, scheme, headers, body)
        if budget.abort is not None and budget.abort.is_set():
            raise _error("preempted")
        if budget.expired():
            raise _error("deadline")
        addresses = self._resolve(host, port, budget)
        self._check_destination(scheme, host, addresses, require_local)
        conn = self._connect(addresses, port, budget)
        try:
            conn.start_watchdog()
            if scheme == "https":
                self._handshake(conn, host)
            machine = h11.Connection(h11.CLIENT, max_incomplete_event_size=self._max_head)
            try:
                data = machine.send(h11.Request(method="POST", target=target, headers=header_list))
                data += machine.send(h11.Data(data=body)) + machine.send(h11.EndOfMessage())
            except h11.ProtocolError:
                raise _error("client") from None
            conn.send_all(data)
            head, headbuf = self._read_head(conn, machine)
            return _Response(conn, machine, head, headbuf, self._max_head, self._max_body, read_headers)
        except BaseException as exc:
            conn.close()
            if isinstance(exc, ProviderError):
                raise
            if conn.fired.is_set():
                raise _error("deadline") from None
            raise

    # steps

    @staticmethod
    def _parse(url: str) -> tuple[str, str, int, str]:
        try:
            _check_text(url)
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise _error("client") from None
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            raise _error("client")
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if any(c in target for c in (" ", "\t")):
            raise _error("client")
        return scheme, parts.hostname, port or (443 if scheme == "https" else 80), target

    @staticmethod
    def _headers(host: str, port: int, scheme: str, headers: dict[str, str], body: bytes) -> list[tuple[str, str]]:
        if not isinstance(body, bytes):
            raise _error("client")
        shown_host = f"[{host}]" if ":" in host else host
        if port != (443 if scheme == "https" else 80):
            shown_host = f"{shown_host}:{port}"
        result = [("Host", shown_host), ("Content-Length", str(len(body))), ("Connection", "close")]
        for name, value in headers.items():
            if not isinstance(name, str) or not isinstance(value, str) or not _TOKEN.match(name):
                raise _error("client")
            _check_text(value)
            if name.lower() not in _OWN_HEADERS:
                result.append((name, value))
        return result

    def _resolve(self, host: str, port: int, budget: Budget) -> list[tuple[int, str]]:
        """Resolution in a daemon thread, awaited at most min(connect_s, remaining)."""
        outcome: list = []
        done = threading.Event()

        def work() -> None:
            try:
                outcome.append(self._resolver(host, port, type=socket.SOCK_STREAM))
            except BaseException:  # noqa: BLE001 - reported as a bare kind
                outcome.append(None)
            finally:
                done.set()

        threading.Thread(target=work, daemon=True).start()
        done.wait(min(budget.connect_s, budget.remaining()))
        if not done.is_set():
            raise _error("deadline" if budget.expired() else "timeout")
        infos = outcome[0]
        if not infos:
            raise _error("connect")
        resolved: list[tuple[int, str]] = []
        for info in infos:
            try:
                family, address = int(info[0]), str(info[4][0])
            except (IndexError, TypeError, ValueError):
                continue
            if (family, address) not in resolved:
                resolved.append((family, address))
        if not resolved:
            raise _error("connect")
        return resolved

    def _check_destination(self, scheme: str, host: str, addresses: list[tuple[int, str]],
                           require_local: bool) -> None:
        names = [address for _, address in addresses]
        if scheme == "http" and not all(_is_loopback(a) for a in names):
            raise _error("not_local")
        if require_local:
            try:
                local = bool(self._is_local(host, list(names)))
            except Exception:  # noqa: BLE001 - fail closed
                local = False
            if not local:
                raise _error("not_local")

    @staticmethod
    def _connect(addresses: list[tuple[int, str]], port: int, budget: Budget) -> _Connection:
        for family, address in addresses:
            if budget.expired():
                raise _error("deadline")
            try:
                sock = _create_socket(family)
            except OSError:
                continue
            conn = _Connection(sock, budget.deadline, budget.read_s, budget.abort)
            try:
                sock.setblocking(False)
                sockaddr = (address, port, 0, 0) if family == socket.AF_INET6 else (address, port)
                code = sock.connect_ex(sockaddr)
                if code != 0:
                    conn.wait(selectors.EVENT_WRITE, budget.connect_s)
                    if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) != 0:
                        raise _error("connect")
                return conn
            except ProviderError as exc:
                conn.close()
                if exc.kind in ("deadline", "preempted"):
                    raise
            except OSError:
                conn.close()
        raise _error("connect")

    def _handshake(self, conn: _Connection, host: str) -> None:
        try:
            wrapped = self._ssl_context.wrap_socket(conn.sock, server_hostname=host,
                                                    do_handshake_on_connect=False)
        except (ssl.SSLError, ValueError):
            raise _error("tls") from None
        except OSError:
            raise _error("connect") from None
        conn.retarget(wrapped, tls=True)
        while True:
            conn.check_deadline()
            try:
                wrapped.do_handshake()
                return
            except ssl.SSLWantReadError:
                conn.wait(selectors.EVENT_READ, conn.deadline - time.monotonic())
            except ssl.SSLWantWriteError:
                conn.wait(selectors.EVENT_WRITE, conn.deadline - time.monotonic())
            except ssl.SSLError:
                raise _error("deadline" if conn.fired.is_set() else "tls") from None
            except (OSError, AttributeError, ValueError):
                raise _error("deadline" if conn.fired.is_set() else "connect") from None

    def _read_head(self, conn: _Connection, machine: h11.Connection) -> tuple[h11.Response, bytearray]:
        """Read heads (skipping interim ones), measuring each in our own buffer before h11 sees it."""
        buf = bytearray()
        scanned = 0
        got_bytes = False
        while True:
            match = _BLANK_LINE.search(buf, max(0, scanned - 3))
            if match:
                end = match.end()
                if end > self._max_head:
                    raise _error("invalid_response")
                machine.receive_data(bytes(buf[:end]))
                del buf[:end]
                scanned = 0
                try:
                    event = machine.next_event()
                except h11.ProtocolError:
                    raise _error("invalid_response") from None
                if isinstance(event, h11.InformationalResponse):
                    continue
                if isinstance(event, h11.Response):
                    return event, buf
                raise _error("invalid_response")
            if len(buf) > self._max_head:
                raise _error("invalid_response")
            scanned = len(buf)
            data = conn.recv()
            if not data:
                raise _error("invalid_response" if (buf or got_bytes) else "connect")
            got_bytes = True
            buf += data
