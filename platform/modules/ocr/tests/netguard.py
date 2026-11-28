"""Network guard for the OCR tests: assert that a block of code opened no socket, and on which threads.

`NetworkGuard` is a context manager. The first use installs one process-wide audit hook
(`sys.addaudithook`; a hook cannot be removed), which stays inert while no guard is active.
While a guard is active it records name resolution and socket connects from every thread.
On exit the guard is deactivated: nothing it installed keeps recording.

Limit: it sees THIS process only, never a child. An audit hook belongs to the interpreter that
installed it, so a socket opened by a child process (a tool, the worker) is invisible to it.
A test using it may claim "the parent opened no socket", never "nothing opened a socket".
"""
import sys
import threading
from dataclasses import dataclass
from typing import Any

WATCHED_EVENTS = frozenset({"socket.getaddrinfo", "socket.gethostbyname", "socket.connect", "socket.connect_ex"})
_CONNECT_EVENTS = frozenset({"socket.connect", "socket.connect_ex"})

_lock = threading.Lock()
_active: list["NetworkGuard"] = []
_installed = False


@dataclass(frozen=True)
class GuardEvent:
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
    record = GuardEvent(event, threading.get_ident(), address)
    for guard in tuple(_active):
        guard._record(record)


def _install() -> None:
    global _installed
    with _lock:
        if not _installed:
            sys.addaudithook(_hook)
            _installed = True


class NetworkGuard:
    def __init__(self) -> None:
        self._events: list[GuardEvent] = []
        self._events_lock = threading.Lock()

    def _record(self, record: GuardEvent) -> None:
        with self._events_lock:
            self._events.append(record)

    def __enter__(self) -> "NetworkGuard":
        _install()
        with _lock:
            _active.append(self)
        return self

    def __exit__(self, *exc: object) -> None:
        with _lock:
            if self in _active:
                _active.remove(self)

    @property
    def events(self) -> list[GuardEvent]:
        with self._events_lock:
            return list(self._events)

    def on_thread(self, thread_id: int) -> list[GuardEvent]:
        return [e for e in self.events if e.thread_id == thread_id]

    def connects_to(self, port: int) -> list[GuardEvent]:
        """Connect attempts whose destination port is `port`."""
        return [
            e for e in self.events
            if e.event in _CONNECT_EVENTS and isinstance(e.address, tuple) and len(e.address) >= 2 and e.address[1] == port
        ]

    def assert_no_network(self) -> None:
        events = self.events
        assert not events, f"network activity observed in this process: {[(e.event, e.thread_id) for e in events]}"
