"""proc_watch in-memory store (the test suite and local runs without a database).

Rows are kept as JSON strings and parsed anew on every read: no caller holds a reference into stored data.
It enforces the rules of the SQL triggers and raises StoreRefused where they refuse.
"""
from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from pydantic import ValidationError

from modules.proc_watch.contract import (
    Actor,
    ChangeField,
    Decision,
    ItemChange,
    ItemNotFound,
    ItemSummary,
    ItemStatus,
    PortalEntry,
    RunReport,
    StoreRefused,
    WatchItem,
)


class MemoryWatchStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._run_lock = threading.Lock()
        self._items: dict[int, str] = {}
        self._runs: dict[int, str] = {}
        self._summaries: dict[int, str] = {}

    @contextmanager
    def run_lock(self) -> Iterator[bool]:
        got = self._run_lock.acquire(blocking=False)
        try:
            yield got
        finally:
            if got:
                self._run_lock.release()

    def start_run(self, at: datetime) -> int:
        with self._lock:
            run_id = len(self._runs) + 1
            self._runs[run_id] = RunReport(run_id=run_id, status="running", started_at=at).model_dump_json()
            return run_id

    def finish_run(self, run_id: int, report: RunReport) -> None:
        with self._lock:
            raw = self._runs.get(run_id)
            if raw is None or RunReport.model_validate_json(raw).status != "running":
                raise StoreRefused()
            self._runs[run_id] = report.model_copy(update={"run_id": run_id}).model_dump_json()

    def last_run(self) -> RunReport | None:
        with self._lock:
            return RunReport.model_validate_json(self._runs[max(self._runs)]) if self._runs else None

    def last_finished_run(self) -> RunReport | None:
        with self._lock:
            for run_id in sorted(self._runs, reverse=True):
                report = RunReport.model_validate_json(self._runs[run_id])
                if report.status != "running":
                    return report
            return None

    def _load(self, item_id: int) -> WatchItem | None:
        raw = self._items.get(item_id)
        if raw is None:
            return None
        item = WatchItem.model_validate_json(raw)
        summary = self._summaries.get(item_id)
        return item.model_copy(
            update={"summary": None if summary is None else ItemSummary.model_validate_json(summary)})

    def insert_summary(self, item_id: int, text: str, at: datetime) -> bool:
        try:
            summary = ItemSummary(text=text, created_at=at)
        except ValidationError:  # an empty or too long text: the SQL check refuses it too
            raise StoreRefused() from None
        with self._lock:
            if item_id not in self._items:
                raise StoreRefused()
            if item_id in self._summaries:
                return False
            self._summaries[item_id] = summary.model_dump_json()
            return True

    def insert_item(self, entry: PortalEntry, run_id: int, at: datetime) -> tuple[WatchItem, bool]:
        with self._lock:
            for item_id in sorted(self._items):
                existing = self._load(item_id)
                if existing.link == entry.link:
                    return existing, False
            new_id = len(self._items) + 1
            item = WatchItem(id=new_id, first_seen_at=at, run_id=run_id, status="pending", **entry.model_dump())
            self._items[new_id] = item.model_dump_json()
            return self._load(new_id), True

    def note_change(self, item_id: int, field: ChangeField, value: str | None, run_id: int, at: datetime) -> None:
        with self._lock:
            item = self._load(item_id)
            if item is None:
                raise ItemNotFound()
            item.changes.append(ItemChange(field=field, value=value, seen_at=at, run_id=run_id))
            self._items[item_id] = item.model_dump_json()

    def latest_value(self, item_id: int, field: ChangeField) -> str | None:
        with self._lock:
            item = self._load(item_id)
        if item is None:
            raise ItemNotFound()
        for change in reversed(item.changes):
            if change.field == field:
                return change.value
        return getattr(item, field)

    def items_first_seen_in(self, run_id: int) -> list[WatchItem]:
        with self._lock:
            return [i for i in (self._load(k) for k in sorted(self._items)) if i.run_id == run_id]

    def list_items(self, status: ItemStatus | None, limit: int) -> list[WatchItem]:
        with self._lock:
            items = (self._load(k) for k in sorted(self._items, reverse=True))
            return [i for i in items if status is None or i.status == status][:limit]

    def get_item(self, item_id: int) -> WatchItem | None:
        with self._lock:
            return self._load(item_id)

    def count_pending(self) -> int:
        with self._lock:
            return sum(1 for k in self._items if self._load(k).status == "pending")

    def decide(self, item_id: int, decision: Decision, actor: Actor, note: str | None,
               at: datetime) -> WatchItem | None:
        with self._lock:
            item = self._load(item_id)
            if item is None or item.status != "pending":
                return None
            decided = item.model_copy(update={"status": decision, "decided_by_id": actor.id,
                                              "decided_by": actor.name, "decided_at": at, "decision_note": note})
            self._items[item_id] = decided.model_dump_json()
            return self._load(item_id)
