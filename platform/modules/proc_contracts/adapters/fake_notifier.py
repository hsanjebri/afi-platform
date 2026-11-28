"""Fake notifier for tests: records every message, can fail a given number of times per role."""
from modules.proc_contracts.notify import NotificationFailed


class FakeNotifier:
    channel = "fake"

    def __init__(self, roles=("procurement_officer", "director_general"), fail: dict[str, int] | None = None):
        self._roles = frozenset(roles)
        self.fail = dict(fail or {})        # role -> number of sends that fail before one succeeds
        self.sent: list[tuple[str, str]] = []   # (role, text), successful sends only
        self.attempts: list[str] = []           # every attempt, by role

    def roles(self) -> frozenset[str]:
        return self._roles

    def send(self, role: str, text: str) -> None:
        self.attempts.append(role)
        if self.fail.get(role, 0) > 0:
            self.fail[role] -= 1
            raise NotificationFailed("HTTP 502")
        self.sent.append((role, text))
