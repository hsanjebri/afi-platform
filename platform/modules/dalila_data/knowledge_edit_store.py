"""Store of the knowledge edits and of the outbox of their audit events.

`EditStore` is the port; `MemoryEditStore` is the memory adapter (tests, `DALILA_KNOWLEDGE_EDIT_STORE=memory`) and
`adapters/knowledge_edit_sql.py` the PostgreSQL one. The store holds already-clean text only: the service refuses
anything with personal data before it gets here.
"""
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from modules.dalila_data.contract import KnowledgeEdit, KnowledgeEditRefused
from modules.dalila_data.settings import get_dalila_settings


@dataclass(frozen=True)
class AuditItem:
    """An audit event waiting in the outbox. `details` holds ids and lengths, never text."""
    dedupe_key: str
    action: str
    at: datetime
    actor: str
    target: str
    details: dict[str, Any] = field(default_factory=dict)


class EditStore(Protocol):
    def add(self, edit: KnowledgeEdit, audit: AuditItem) -> None: ...
    def get(self, edit_id: str) -> KnowledgeEdit | None: ...
    def list_edits(self, entry_id: str | None, limit: int) -> list[KnowledgeEdit]: ...
    def undo(self, edit_id: str, by: str, at: datetime, audit: AuditItem) -> KnowledgeEdit: ...
    def active(self) -> dict[str, KnowledgeEdit]:
        """The latest edit not undone, by entry id."""
    def unaudited(self) -> list[AuditItem]: ...
    def mark_audited(self, dedupe_key: str) -> None: ...


class MemoryEditStore:
    def __init__(self) -> None:
        self._mutex = threading.RLock()
        self._edits: list[KnowledgeEdit] = []          # insertion order
        self._outbox: dict[str, tuple[AuditItem, bool]] = {}

    def add(self, edit: KnowledgeEdit, audit: AuditItem) -> None:
        with self._mutex:
            self._edits.append(edit)
            self._outbox.setdefault(audit.dedupe_key, (audit, False))

    def get(self, edit_id: str) -> KnowledgeEdit | None:
        with self._mutex:
            return next((e for e in self._edits if e.edit_id == edit_id), None)

    def list_edits(self, entry_id: str | None, limit: int) -> list[KnowledgeEdit]:
        with self._mutex:
            found = [e for e in reversed(self._edits) if entry_id is None or e.entry_id == entry_id]
            return found[:limit]

    def undo(self, edit_id: str, by: str, at: datetime, audit: AuditItem) -> KnowledgeEdit:
        with self._mutex:
            for index, edit in enumerate(self._edits):
                if edit.edit_id == edit_id:
                    if edit.undone:
                        raise KnowledgeEditRefused("already_undone")
                    done = edit.model_copy(update={"undone": True, "undone_by": by, "undone_at": at})
                    self._edits[index] = done
                    self._outbox.setdefault(audit.dedupe_key, (audit, False))
                    return done
            raise KnowledgeEditRefused("unknown_edit")

    def active(self) -> dict[str, KnowledgeEdit]:
        with self._mutex:
            latest: dict[str, KnowledgeEdit] = {}
            for edit in self._edits:
                if not edit.undone:
                    latest[edit.entry_id] = edit
            return latest

    def unaudited(self) -> list[AuditItem]:
        with self._mutex:
            return [item for item, done in self._outbox.values() if not done]

    def mark_audited(self, dedupe_key: str) -> None:
        with self._mutex:
            if dedupe_key in self._outbox:
                self._outbox[dedupe_key] = (self._outbox[dedupe_key][0], True)


_memory = MemoryEditStore()


def reset() -> None:
    """Forget everything held by the module-global memory store (tests)."""
    global _memory
    _memory = MemoryEditStore()


def store() -> EditStore:
    if get_dalila_settings().knowledge_edit_store == "memory":
        return _memory
    from modules.dalila_data.adapters.knowledge_edit_sql import SqlEditStore
    return SqlEditStore()


__all__ = ["AuditItem", "EditStore", "MemoryEditStore", "reset", "store"]
