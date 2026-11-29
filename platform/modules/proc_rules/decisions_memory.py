"""In-memory decision log: tests and local runs without a database."""
from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

from modules.proc_rules.decisions import RuleDecision


class MemoryDecisionStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: list[RuleDecision] = []

    def append(self, decision: RuleDecision) -> RuleDecision:
        with self._lock:
            now = datetime.now(UTC)
            same_rule = [r.effective_at for r in self._rows if r.rule_id == decision.rule_id and r.effective_at]
            if same_rule and now <= max(same_rule):  # commit order per rule is also time order
                now = max(same_rule) + timedelta(microseconds=1)
            stored = decision.model_copy(update={"decision_id": len(self._rows) + 1, "effective_at": now})
            self._rows.append(stored)
            return stored

    def list(self, rule_id: str | None = None) -> list[RuleDecision]:
        with self._lock:
            return [r for r in self._rows if rule_id is None or r.rule_id == rule_id]
