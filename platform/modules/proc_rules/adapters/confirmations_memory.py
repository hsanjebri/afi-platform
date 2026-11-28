"""In-memory confirmation store: tests and local runs without a database."""
from __future__ import annotations

import threading

from modules.proc_rules.confirmations import RuleConfirmation


def _key(c: RuleConfirmation) -> tuple:
    return (c.rule_id, c.fingerprint, c.text_id, c.article, c.version, c.confirmed_by)


class MemoryConfirmationStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: list[RuleConfirmation] = []

    def add(self, confirmation: RuleConfirmation) -> RuleConfirmation:
        with self._lock:
            for row in self._rows:
                if _key(row) == _key(confirmation):
                    return row
            stored = confirmation.model_copy(update={"id": len(self._rows) + 1})
            self._rows.append(stored)
            return stored

    def list(self, rule_id: str | None = None) -> list[RuleConfirmation]:
        with self._lock:
            return [r for r in self._rows if rule_id is None or r.rule_id == rule_id]
