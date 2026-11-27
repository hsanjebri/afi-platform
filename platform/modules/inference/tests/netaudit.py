"""Network audit for tests: assert that a block of code opened no connection, and on which threads.

`NetworkAudit` is a context manager. The first use installs one process-wide audit hook
(`sys.addaudithook`; a hook cannot be removed), which stays inert while no audit is active.
While an audit is active it records name resolution and socket connects from every thread.
On exit the audit is deactivated: nothing it installed keeps recording.

Limit: libpq connects outside Python's `socket` module, so it is not seen here. Database
connections are observed with a SQLAlchemy `do_connect` listener instead.
"""
import sys
import threading
from dataclasses import dataclass
from typing import Any

WATCHED_EVENTS = frozenset({"socket.getaddrinfo", "socket.gethostbyname", "socket.connect", "socket.connect_ex"})
_CONNECT_EVENTS = frozenset({"socket.connect", "socket.connect_ex"})

_lock = threading.Lock()
_active: list["NetworkAudit"] = []
_installed = False


@dataclass(frozen=True)
class AuditEvent:
    event: str
    thread_id: int
    address: Any  # (host, port) for resolution and connect; the host name for gethostbyname


def _hook(event: str, args: tuple) -> None:
    if event not in WATCHED_EVENTS or not _active:
        return
    if event == "socket.getaddrinfo":
        address: Any = (args[0], args[1])
    elif event == "socket.gethostbyname":
        address = args[0]
    else:
        address = args[1]
    record = AuditEvent(event, threading.get_ident(), address)
    for audit in tuple(_active):
        audit._record(record)


def _install() -> None:
    global _installed
    with _lock:
        if not _installed:
            sys.addaudithook(_hook)
            _installed = True


class NetworkAudit:
    def __init__(self) -> None:
        self._events: list[AuditEvent] = []
        self._events_lock = threading.Lock()

    def _record(self, record: AuditEvent) -> None:
        with self._events_lock:
            self._events.append(record)

    def __enter__(self) -> "NetworkAudit":
        _install()
        with _lock:
            _active.append(self)
        return self

    def __exit__(self, *exc: object) -> None:
        with _lock:
            if self in _active:
                _active.remove(self)

    @property
    def events(self) -> list[AuditEvent]:
        with self._events_lock:
            return list(self._events)

    def on_thread(self, thread_id: int) -> list[AuditEvent]:
        return [e for e in self.events if e.thread_id == thread_id]

    def connects_to(self, port: int) -> list[AuditEvent]:
        """Connect attempts whose destination port is `port`."""
        found = []
        for e in self.events:
            if e.event in _CONNECT_EVENTS and isinstance(e.address, tuple) and len(e.address) >= 2 and e.address[1] == port:
                found.append(e)
        return found

    def assert_no_network(self) -> None:
        events = self.events
        assert not events, f"network activity observed: {[(e.event, e.thread_id) for e in events]}"
