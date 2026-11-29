"""The edits on PostgreSQL: migration 0003, the same behaviour as memory, and the audit outbox surviving a restart."""
import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.audit import contract as audit
from modules.dalila_data import contract, knowledge_edit
from modules.dalila_data.settings import get_dalila_settings
from modules.dalila_data.tests.knowledge_edit_helpers import ACTOR, LATER, NOW, Trail

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


@pytest.fixture
def sql(monkeypatch):
    monkeypatch.setenv("DALILA_KNOWLEDGE_EDIT_STORE", "db")
    get_dalila_settings.cache_clear()
    trail = Trail()
    monkeypatch.setattr(audit, "record", trail)
    monkeypatch.setattr(knowledge_edit, "_entry_ids", lambda: {"1", "3"})
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
        finally:
            engine.dispose()
        with configured_database(url):
            yield trail
    get_dalila_settings.cache_clear()


def test_edit_list_and_undo_round_trip(sql):
    first = contract.propose_knowledge_edit("1", "q1", "a1", ["k"], by=ACTOR, now=NOW)
    second = contract.propose_knowledge_edit("3", "q3", "a3", [], by=ACTOR, now=LATER)
    assert [e.edit_id for e in contract.list_knowledge_edits()] == [second.edit_id, first.edit_id]
    assert contract.list_knowledge_edits("1")[0].keywords == ["k"]
    done = contract.undo_knowledge_edit(first.edit_id, by="boss", now=LATER)
    assert (done.undone, done.undone_by) == (True, "boss")
    with pytest.raises(contract.KnowledgeEditRefused) as refused:
        contract.undo_knowledge_edit(first.edit_id, by="boss", now=LATER)
    assert refused.value.reason == "already_undone"
    with pytest.raises(contract.KnowledgeEditRefused) as refused:
        contract.undo_knowledge_edit("nope", by="boss", now=LATER)
    assert refused.value.reason == "unknown_edit"
    assert len(sql.entries) == 3


def test_a_failing_trail_leaves_the_event_in_the_outbox(sql):
    sql.fail = True
    with pytest.raises(contract.KnowledgeEditAuditPending):
        contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    sql.fail = False
    contract.propose_knowledge_edit("3", "q", "a", [], by=ACTOR, now=LATER)
    assert len(sql.entries) == 2
