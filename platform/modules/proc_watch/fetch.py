"""Bounded page fetcher: one time budget over name lookup, connection, TLS, headers and body.

Standard library only. https to the one allowed host, no redirect followed, identity encoding, a byte cap on the
body. A watchdog timer shuts the socket down when the page budget ends, so any blocked read fails at once.
"""
import http.client
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

from modules.proc_watch.contract import (
    FetchContentRefused, FetchDeadline, FetchFailed, FetchHttpStatus, FetchNetwork, FetchRedirect, FetchRefused,
    FetchTooLarge)
from modules.proc_watch.settings import WatchSettings

USER_AGENT = "afi-rassed-watch/1"
CHUNK = 65536
MIN_TIMEOUT = 0.05


def _system_resolver(host: str) -> list[tuple[str, int]]:
    infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return [(info[4][0], info[4][1]) for info in infos]


def _system_wrap_tls(sock: socket.socket, host: str) -> ssl.SSLSocket:
    return ssl.create_default_context().wrap_socket(sock, server_hostname=host)


class PortalFetcher:
    def __init__(self, settings: WatchSettings, *, resolver=None, wrap_tls=None, clock=time.monotonic):
        self._settings = settings
        self._resolver = resolver or _system_resolver
        self._wrap_tls = wrap_tls or _system_wrap_tls
        self._clock = clock

    def _check_url(self, url: str) -> tuple[str, str]:
        try:
            parts = urlsplit(url)
            host, port = parts.hostname, parts.port
        except ValueError:
            raise FetchRefused() from None
        allowed = self._settings.allowed_host
        if (parts.scheme != "https" or not allowed or host != allowed or parts.username is not None
                or parts.password is not None or port not in (None, 443)):
            raise FetchRefused()
        path = parts.path or "/"
        return host, path + ("?" + parts.query if parts.query else "")

    def get(self, url: str) -> bytes:
        host, target = self._check_url(url)
        deadline = self._clock() + self._settings.fetch_seconds
        read_seconds = self._settings.read_seconds

        def remaining() -> float:
            return deadline - self._clock()

        def step_timeout() -> float:
            return max(MIN_TIMEOUT, min(remaining(), read_seconds))

        addresses = self._resolve(host, remaining)

        expired = threading.Event()
        lock = threading.Lock()
        victims: list[socket.socket] = []

        def track(sock: socket.socket) -> None:
            with lock:
                victims.append(sock)
            if expired.is_set():
                _kill(sock)

        def fire() -> None:
            expired.set()
            with lock:
                socks = list(victims)
            for sock in socks:
                _kill(sock)

        timer = threading.Timer(max(0.0, remaining()), fire)
        timer.daemon = True
        timer.start()
        conn = None
        raw = None
        failure = None
        try:
            if remaining() <= 0:
                raise FetchDeadline()
            raw = socket.create_connection(addresses[0], timeout=step_timeout())
            # TLS wrapping detaches the raw socket; a duplicate keeps a handle the watchdog can shut down.
            track(raw.dup())
            raw.settimeout(step_timeout())
            tls_sock = self._wrap_tls(raw, host)
            track(tls_sock)
            conn = http.client.HTTPSConnection(host)
            conn.sock = tls_sock
            tls_sock.settimeout(step_timeout())
            conn.request("GET", target, headers={
                "Host": host, "User-Agent": USER_AGENT, "Accept": "text/html",
                "Accept-Encoding": "identity", "Connection": "close"})
            tls_sock.settimeout(step_timeout())
            response = conn.getresponse()
            body = self._read_body(response, tls_sock, step_timeout, expired)
            if expired.is_set():
                raise FetchDeadline()
            return body
        except FetchFailed as error:
            # http.client treats an early end of stream as the end of the headers, so a page cut by the
            # watchdog can surface as a refusal; the expired budget is the real reason.
            if expired.is_set() and not isinstance(error, FetchDeadline):
                failure = FetchDeadline
            else:
                raise
        except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError):
            failure = FetchDeadline if expired.is_set() or remaining() <= 0 else FetchNetwork
        finally:
            timer.cancel()
            if conn is not None:
                _close(conn)
            if raw is not None:
                _close(raw)
            with lock:
                socks = list(victims)
            for sock in socks:
                _close(sock)
        raise failure() from None

    def _resolve(self, host: str, remaining) -> list[tuple[str, int]]:
        box: dict = {}

        def work() -> None:
            try:
                box["addresses"] = list(self._resolver(host))
            except BaseException:  # noqa: BLE001 - only the fact of failure is kept, never peer text
                box["failed"] = True

        thread = threading.Thread(target=work, name="watch-resolver", daemon=True)
        thread.start()
        thread.join(max(0.0, remaining()))
        if thread.is_alive():
            raise FetchDeadline()
        if box.get("failed") or not box.get("addresses"):
            raise FetchNetwork()
        return box["addresses"]

    def _read_body(self, response, sock, step_timeout, expired) -> bytes:
        limit = self._settings.page_bytes
        status = response.status
        if 300 <= status < 400:
            raise FetchRedirect()
        if status != 200:
            raise FetchHttpStatus()
        content_type = response.getheader("Content-Type")
        if content_type is None:  # headers cut short by the peer: http.client reports them as empty
            raise FetchNetwork()
        media = content_type.split(";")[0].strip().lower()
        encoding = (response.getheader("Content-Encoding") or "identity").strip().lower()
        if media != "text/html" or encoding != "identity":
            raise FetchContentRefused()
        declared = response.getheader("Content-Length")
        size = None
        if declared is not None:
            try:
                size = int(declared)
            except ValueError:
                raise FetchContentRefused() from None
            if size > limit:
                raise FetchTooLarge()
        body = bytearray()
        while True:
            sock.settimeout(step_timeout())
            chunk = response.read1(CHUNK)
            if not chunk:
                if expired.is_set():
                    raise FetchDeadline()
                if size is not None and len(body) < size:
                    raise FetchNetwork()
                return bytes(body)
            body += chunk
            if len(body) > limit:
                raise FetchTooLarge()


def _kill(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except Exception:  # noqa: BLE001
        pass
    _close(sock)


def _close(target) -> None:
    try:
        target.close()
    except Exception:  # noqa: BLE001
        pass
