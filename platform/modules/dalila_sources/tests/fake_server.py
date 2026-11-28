"""A raw-socket fake HTTP server for the fetcher tests: 127.0.0.1 only, ephemeral port, daemon threads.

`FakeServer(handler, tls=None)`: `handler` is a behaviour instance or a function taking the `RecordedRequest` and
returning one. Behaviours: `Respond`, `Redirect`, `Hang`, `TrickleBody`, `TrickleHeaders`, `Endless`, `BigHead`,
`Gzip`, `Raw`, `EndlessHead`; server mode (taken before any request): `StallHandshake`. Trickles run until the server is stopped or
the client goes away. With `tls=(certfile, keyfile)` accepted sockets are wrapped server-side.
Everything served is invented test data.
"""

from __future__ import annotations

import gzip as gziplib
import socket
import ssl
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

_STEP_S = 0.05


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    path: str
    headers: dict[str, str]  # names lower-cased


@dataclass(frozen=True)
class Respond:
    status: int = 200
    headers: Iterable[tuple[str, str]] = ()
    body: bytes = b""
    chunked: bool = False


@dataclass(frozen=True)
class Redirect:
    location: str
    status: int = 302


@dataclass(frozen=True)
class Hang:
    """Read the request, never answer."""


@dataclass(frozen=True)
class TrickleBody:
    """A head promising a long body, then one byte per 50 ms (forever when `total` is None)."""

    total: int | None = None


@dataclass(frozen=True)
class TrickleHeaders:
    """A status line, then a header that never ends, one byte per 50 ms."""


@dataclass(frozen=True)
class Endless:
    """A 200 head without Content-Length, then bytes as fast as the client reads, until it goes away."""

    content_type: str = "text/html"


@dataclass(frozen=True)
class BigHead:
    """A response whose head (status line to blank line) is exactly `size` bytes, then `body`."""

    size: int = 70_048
    body: bytes = b""


@dataclass(frozen=True)
class EndlessHead:
    """A status line and one header whose value never ends, sent as fast as the client reads."""


@dataclass(frozen=True)
class Gzip:
    """`body` gzip-compressed, with Content-Encoding: gzip."""

    body: bytes
    content_type: str = "text/html"
    encoding: str = "gzip"


@dataclass(frozen=True)
class Raw:
    data: bytes = b""


@dataclass(frozen=True)
class StallHandshake:
    """Accept the TCP connection and never answer."""


class FakeServer:
    def __init__(self, handler, *, tls: tuple[Path, Path] | None = None):
        self._handler = handler
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._conns: list[socket.socket] = []
        self.requests: list[RecordedRequest] = []
        self.connection_count = 0
        self._tls_context: ssl.SSLContext | None = None
        if tls is not None:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(str(tls[0]), str(tls[1]))
            self._tls_context = context
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(16)
        self._listener.settimeout(0.1)
        self.host = "127.0.0.1"
        self.port: int = self._listener.getsockname()[1]
        self.url = f"{'https' if tls else 'http'}://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def __enter__(self) -> FakeServer:
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    def stop(self) -> None:
        self._stop.set()
        try:
            self._listener.close()
        except OSError:
            pass
        with self._lock:
            conns = list(self._conns)
        for conn in conns:
            try:
                socket.socket.shutdown(conn, socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass
        self._thread.join(0.5)

    # internals

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with self._lock:
                self.connection_count += 1
                self._conns.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(5)
            if isinstance(self._handler, StallHandshake):
                self._stop.wait()
                return
            if self._tls_context is not None:
                conn = self._tls_context.wrap_socket(conn, server_side=True)
                with self._lock:
                    self._conns.append(conn)
            request = self._read_request(conn)
            if request is None:
                return
            with self._lock:
                self.requests.append(request)
            behaviour = self._handler(request) if callable(self._handler) else self._handler
            self._play(conn, behaviour)
        except (OSError, ssl.SSLError, ValueError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    @staticmethod
    def _read_request(conn: socket.socket) -> RecordedRequest | None:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(65_536)
            if not chunk:
                return None
            data += chunk
        head, _, _ = data.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        method, path, _version = lines[0].split(" ", 2)
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        return RecordedRequest(method, path, headers)

    def _trickle(self, conn: socket.socket, data: bytes, *, forever: bytes | None = None) -> None:
        index = 0
        while not self._stop.is_set():
            if index < len(data):
                byte = data[index : index + 1]
            elif forever is not None:
                byte = forever
            else:
                self._stop.wait()
                return
            index += 1
            conn.sendall(byte)
            self._stop.wait(_STEP_S)

    def _play(self, conn: socket.socket, behaviour) -> None:
        if isinstance(behaviour, Respond):
            conn.sendall(self._render(behaviour))
        elif isinstance(behaviour, Redirect):
            conn.sendall(self._render(Respond(behaviour.status, (("Location", behaviour.location),))))
        elif isinstance(behaviour, Hang):
            self._stop.wait()
        elif isinstance(behaviour, TrickleHeaders):
            self._trickle(conn, b"HTTP/1.1 200 OK\r\nX-Slow: ", forever=b"x")
        elif isinstance(behaviour, TrickleBody):
            length = behaviour.total if behaviour.total is not None else 1_000_000
            conn.sendall(
                f"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: {length}\r\n"
                "Connection: close\r\n\r\n".encode()
            )
            if behaviour.total is None:
                self._trickle(conn, b"x" * 100_000)
            else:
                for _ in range(behaviour.total):
                    conn.sendall(b"x")
                    self._stop.wait(_STEP_S)
        elif isinstance(behaviour, Endless):
            conn.sendall(
                f"HTTP/1.1 200 OK\r\nContent-Type: {behaviour.content_type}\r\nConnection: close\r\n\r\n".encode()
            )
            block = b"a" * 65_536
            while not self._stop.is_set():
                conn.sendall(block)
        elif isinstance(behaviour, EndlessHead):
            conn.sendall(b"HTTP/1.1 200 OK\r\nX: ")
            block = b"a" * 65_536
            while not self._stop.is_set():
                conn.sendall(block)
        elif isinstance(behaviour, Gzip):
            self._play(
                conn,
                Respond(
                    200,
                    (("Content-Type", behaviour.content_type), ("Content-Encoding", behaviour.encoding)),
                    gziplib.compress(behaviour.body),
                ),
            )
        elif isinstance(behaviour, Raw):
            conn.sendall(behaviour.data)
        elif isinstance(behaviour, BigHead):
            fixed = b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(behaviour.body)).encode() + b"\r\nX-Pad: "
            pad = behaviour.size - len(fixed) - len(b"\r\n\r\n")
            if pad < 0:
                raise ValueError("size too small")
            conn.sendall(fixed + b"a" * pad + b"\r\n\r\n" + behaviour.body)

    @staticmethod
    def _render(response: Respond) -> bytes:
        head = [f"HTTP/1.1 {response.status} Fake"]
        head += [f"{name}: {value}" for name, value in response.headers]
        if response.chunked:
            head.append("Transfer-Encoding: chunked")
            half = len(response.body) // 2
            parts = [response.body[:half], response.body[half:]]
            body = b"".join(f"{len(p):x}\r\n".encode() + p + b"\r\n" for p in parts if p) + b"0\r\n\r\n"
        else:
            head.append(f"Content-Length: {len(response.body)}")
            body = response.body
        head.append("Connection: close")
        return ("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body
