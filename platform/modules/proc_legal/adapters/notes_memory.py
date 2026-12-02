"""In-memory internal notes and amendment links (tests and LEGAL_STORE=memory)."""
from __future__ import annotations

import threading
from datetime import UTC, datetime

from modules.proc_legal.contract import AmendmentLink, InternalNote


class MemoryNoteStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._notes: list[InternalNote] = []
        self._links: list[AmendmentLink] = []

    def add_note(self, note: InternalNote) -> InternalNote:
        with self._lock:
            stored = InternalNote(**note.model_dump(exclude={"status", "revision", "recorded_at"}) | {
                "recorded_at": datetime.now(UTC), "revision": len(self._notes) + 1})
            self._notes.append(stored)
            return stored

    def latest_note(self, note_id: str) -> InternalNote | None:
        with self._lock:
            found = [n for n in self._notes if n.note_id == note_id]
        return found[-1] if found else None

    def list_notes(self) -> list[InternalNote]:
        with self._lock:
            latest: dict[str, InternalNote] = {}
            for note in self._notes:
                latest[note.note_id] = note
        return [latest[key] for key in sorted(latest)]

    def add_amendment(self, link: AmendmentLink) -> AmendmentLink:
        with self._lock:
            stored = link.model_copy(update={"at": datetime.now(UTC), "link_id": len(self._links) + 1})
            self._links.append(stored)
            return stored

    def amendments(self, text_id: str | None = None) -> list[AmendmentLink]:
        with self._lock:
            return [l for l in self._links if text_id is None or l.text_id == text_id]
