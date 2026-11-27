"""audit in-memory store (the test suite and local runs without a database).

Each event is kept as its JSON string and parsed anew on every read: no caller holds a reference into stored data.
"""
from __future__ import annotations

import threading
from datetime import UTC, datetime

from modules.audit.contract import AuditEvent


class MemoryAuditStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: list[tuple[int, str, str]] = []  # (id, dedupe_key, json)
        self._by_key: dict[str, int] = {}

    @staticmethod
    def _load(row: tuple[int, str, str]) -> AuditEvent:
        event = AuditEvent.model_validate_json(row[2])
        return event.model_copy(update={"id": str(row[0])})

    def append(self, event: AuditEvent) -> AuditEvent:
        with self._lock:
            known = self._by_key.get(event.dedupe_key)
            if known is not None:
                return self._load(self._rows[known - 1])
            new_id = len(self._rows) + 1
            stored = event.model_copy(update={"id": None, "recorded_at": datetime.now(UTC)}).model_dump_json()
            self._rows.append((new_id, event.dedupe_key, stored))
            self._by_key[event.dedupe_key] = new_id
            return self._load(self._rows[-1])

    def get(self, event_id: int) -> AuditEvent | None:
        with self._lock:
            if 1 <= event_id <= len(self._rows):
                return self._load(self._rows[event_id - 1])
            return None

    def list(self, target: str | None, module: str | None, limit: int) -> list[AuditEvent]:
        with self._lock:
            out: list[AuditEvent] = []
            for row in reversed(self._rows):
                event = self._load(row)
                if target is not None and event.target != target:
                    continue
                if module is not None and event.module != module:
                    continue
                out.append(event)
                if len(out) >= limit:
                    break
            return out

    def existing(self, keys: list[str]) -> set[str]:
        with self._lock:
            return {k for k in keys if k in self._by_key}

    def ping(self) -> dict:
        with self._lock:
            return {"store": "memory", "events": len(self._rows)}
