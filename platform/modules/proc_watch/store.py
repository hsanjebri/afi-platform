"""The proc_watch store protocol, implemented by the memory adapter (tests, local runs) and the SQL adapter.

Rules both adapters enforce (the SQL side by triggers, the memory side in code, both raising StoreRefused):
- an item is never deleted; its data fields never change; once decided it never changes again;
- a change note (item_changes) is append-only and can be added to a decided item;
- a summary is written once per item and never changed or deleted;
- a run is only finished from `running`, and never deleted.
Each write method is its own transaction: a failure on one item leaves the others intact.
"""
from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from modules.proc_watch.contract import (
    Actor,
    ChangeField,
    Decision,
    ItemStatus,
    PortalEntry,
    RunReport,
    StoreRefused,  # noqa: F401  (raised by the adapters; re-exported for the service)
    WatchItem,
)


class WatchStore(Protocol):
    def run_lock(self) -> AbstractContextManager[bool]:
        """Context manager yielding True when this caller holds the run lock, False when another run holds it."""
        ...

    def start_run(self, at: datetime) -> int:
        """Create a run in status `running`; returns its id."""
        ...

    def finish_run(self, run_id: int, report: RunReport) -> None:
        """Store the final report of a run; StoreRefused unless the run is still `running`."""
        ...

    def last_run(self) -> RunReport | None:
        """The run with the highest id, whatever its status."""
        ...

    def last_finished_run(self) -> RunReport | None:
        """The highest-id run that has been finished (status other than `running`)."""
        ...

    def insert_item(self, entry: PortalEntry, run_id: int, at: datetime) -> tuple[WatchItem, bool]:
        """Insert as pending, idempotent on the link; returns (item, True) if created, else (existing, False)."""
        ...

    def note_change(self, item_id: int, field: ChangeField, value: str | None, run_id: int, at: datetime) -> None:
        """Append a change note; ItemNotFound when the item does not exist."""
        ...

    def latest_value(self, item_id: int, field: ChangeField) -> str | None:
        """The last noted value of the field, or the item's own value when no change was noted."""
        ...

    def items_first_seen_in(self, run_id: int) -> list[WatchItem]:
        """Items created by this run, ordered by id."""
        ...

    def list_items(self, status: ItemStatus | None, limit: int) -> list[WatchItem]:
        """Newest first (id descending)."""
        ...

    def get_item(self, item_id: int) -> WatchItem | None: ...

    def insert_summary(self, item_id: int, text: str, at: datetime) -> bool:
        """Store the item's summary once: True when stored, False when one exists (nothing changes);
        StoreRefused when the item does not exist. Every WatchItem read carries its summary."""
        ...

    def count_pending(self) -> int: ...

    def decide(self, item_id: int, decision: Decision, actor: Actor, note: str | None,
               at: datetime) -> WatchItem | None:
        """Conditional pending -> decided update; None when the item is missing or already decided."""
        ...
