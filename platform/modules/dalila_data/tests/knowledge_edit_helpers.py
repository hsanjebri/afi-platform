"""Shared fixtures of the knowledge edit tests: memory edit store, a fake audit trail, known entry ids, a fixed clock."""
from datetime import UTC, datetime

import pytest

from modules.audit import contract as audit
from modules.dalila_data import knowledge_edit, knowledge_edit_store
from modules.dalila_data.settings import get_dalila_settings
from modules.dalila_data.tests.knowledge_helpers import row

NOW = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
LATER = datetime(2026, 11, 29, 11, 0, tzinfo=UTC)
ACTOR = "agent-1"
ENTRY = "1"


class Trail:
    """Stands for audit.record: validates like the real one, can be told to fail."""

    def __init__(self) -> None:
        self.entries: dict[str, audit.AuditEvent] = {}
        self.fail = False

    def __call__(self, event):
        audit.check_event(event)
        if self.fail:
            raise RuntimeError("audit down")
        self.entries.setdefault(event.dedupe_key, event)
        return event


def source_rows():
    """Rows 1 (active), 2 (inactive) and 3 (active): the table an edit refers to."""
    return [row(id=1), row(id=2, active=False), row(id=3, question="Autre question ?", answer="Autre réponse.")]


@pytest.fixture
def trail(monkeypatch):
    monkeypatch.setenv("DALILA_KNOWLEDGE_EDIT_STORE", "memory")
    get_dalila_settings.cache_clear()
    knowledge_edit_store.reset()
    t = Trail()
    monkeypatch.setattr(audit, "record", t)
    monkeypatch.setattr(knowledge_edit, "_entry_ids", lambda: {"1", "2", "3"})
    yield t
    knowledge_edit_store.reset()
    get_dalila_settings.cache_clear()
