"""Internal notes of AFI and amendment links between corpus versions.

A note is AFI's own internal text; the repository stores its reference and a hash of the text, never the text
itself. A note is `awaiting` until a person records the day it was received; only a received note can back an
internal rule. Amendment links say which version amends, repeals or supersedes which other version of a text.
Both are append-only records of facts, never inputs to a model.
"""
from __future__ import annotations

import threading
from typing import Protocol

from kernel.config import get_settings
from modules.proc_legal.contract import AmendmentLink, InternalNote

_memory = None
_memory_lock = threading.Lock()


class NoteStore(Protocol):
    def add_note(self, note: InternalNote) -> InternalNote:
        """Append one revision of a note and return it with `revision` and `recorded_at` set."""
        ...

    def latest_note(self, note_id: str) -> InternalNote | None:
        """The newest revision of one note, or None."""
        ...

    def list_notes(self) -> list[InternalNote]:
        """One row per note (its newest revision), ordered by note id."""
        ...

    def add_amendment(self, link: AmendmentLink) -> AmendmentLink:
        """Append one link and return it with `link_id` and `at` set."""
        ...

    def amendments(self, text_id: str | None = None) -> list[AmendmentLink]:
        """Links of one text (every text when None), ordered by id."""
        ...


def store() -> NoteStore:
    global _memory
    if get_settings().legal_store == "memory":
        with _memory_lock:
            if _memory is None:
                from modules.proc_legal.adapters.notes_memory import MemoryNoteStore
                _memory = MemoryNoteStore()
            return _memory
    from modules.proc_legal.adapters.notes_sql import SqlNoteStore
    return SqlNoteStore()


def _reset_memory_store() -> None:
    global _memory
    with _memory_lock:
        _memory = None
