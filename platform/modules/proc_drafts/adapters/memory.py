"""proc_drafts in-memory store (the test suite and local runs without a database).

Rows are kept as JSON strings and parsed anew on every read: no caller holds a reference into stored data.
"""
from __future__ import annotations

import threading

from modules.proc_drafts.contract import Draft, DraftEvent, DraftKind, DraftStatus


class MemoryDraftStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._drafts: dict[int, str] = {}
        self._events: list[str] = []

    def insert(self, draft: Draft, event: DraftEvent) -> tuple[Draft, bool]:
        """Insert a pending draft and its first event, or return the pending draft of the same (kind, target)."""
        with self._lock:
            for raw in self._drafts.values():
                existing = Draft.model_validate_json(raw)
                if existing.status == "pending" and (existing.kind, existing.target) == (draft.kind, draft.target):
                    return existing, False
            new_id = len(self._drafts) + 1
            stored = draft.model_copy(update={"id": new_id})
            self._drafts[new_id] = stored.model_dump_json()
            self._append_event(event.model_copy(update={"draft_id": new_id}))
            return Draft.model_validate_json(self._drafts[new_id]), True

    def get(self, draft_id: int) -> Draft | None:
        with self._lock:
            raw = self._drafts.get(draft_id)
            return None if raw is None else Draft.model_validate_json(raw)

    def list(self, status: DraftStatus | None, kind: DraftKind | None, target: str | None,
             limit: int) -> list[Draft]:
        with self._lock:
            out: list[Draft] = []
            for draft_id in sorted(self._drafts, reverse=True):
                draft = Draft.model_validate_json(self._drafts[draft_id])
                if status is not None and draft.status != status:
                    continue
                if kind is not None and draft.kind != kind:
                    continue
                if target is not None and draft.target != target:
                    continue
                out.append(draft)
                if len(out) >= limit:
                    break
            return out

    def save_change(self, updated: Draft, expected_version: int, event: DraftEvent) -> Draft | None:
        """Write the change and its event together, only if the stored draft is still pending at that version."""
        with self._lock:
            raw = self._drafts.get(updated.id)
            if raw is None:
                return None
            current = Draft.model_validate_json(raw)
            if current.status != "pending" or current.version != expected_version:
                return None
            self._drafts[updated.id] = updated.model_dump_json()
            self._append_event(event.model_copy(update={"draft_id": updated.id}))
            return Draft.model_validate_json(self._drafts[updated.id])

    def events(self, draft_id: int) -> list[DraftEvent]:
        with self._lock:
            found = [DraftEvent.model_validate_json(raw) for raw in self._events]
            return [e for e in found if e.draft_id == draft_id]

    def _append_event(self, event: DraftEvent) -> None:
        self._events.append(event.model_copy(update={"id": len(self._events) + 1}).model_dump_json())

    def ping(self) -> dict:
        with self._lock:
            return {"store": "memory", "drafts": len(self._drafts)}
