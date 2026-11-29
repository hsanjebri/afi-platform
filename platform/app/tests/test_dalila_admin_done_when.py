"""Done when (#39): an AFI agent corrects a knowledge entry without a developer.

As a signed-in `afi_agent` over HTTP only: edit an entry, see the new text in what Dalila's semantic layer reads
(`list_knowledge_redacted`), undo the edit, see the old text come back; both steps are in the audit trail with the
agent as actor. The database is a migrated temporary one filled by the synthetic import; the review file is a
temporary one that admits row 1 as it stands.
"""
import json

import pytest

from app.api import app
from kernel import migrations
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.audit import contract as audit
from modules.dalila_data import contract as data
from modules.dalila_data import knowledge_review, service
from modules.dalila_data.settings import get_dalila_settings
from modules.dalila_data.tests.knowledge_helpers import review
from modules.identity.testing import signed_in_client

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

NEW_Q, NEW_A = "Quelle est la surface minimale corrigée ?", "La surface minimale corrigée est de 750 m2."


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setenv("DALILA_KNOWLEDGE_EDIT_STORE", "db")
    get_dalila_settings.cache_clear()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            data.load_synthetic(engine)
        finally:
            engine.dispose()
        with configured_database(url):
            pending = service.classify_knowledge(review=review(ruling=False)).pending
            row_one = next(p for p in pending if p.id == 1)
            admitted = {"ruling": {"decided_on": "2026-11-29", "decided_by_role": "test reviewer",
                                   "reference": "test ruling"},
                        "rows": [{"id": 1, "content_sha256": row_one.content_sha256}]}
            path = tmp_path / "knowledge_review.json"
            path.write_text(json.dumps(admitted), encoding="utf-8")
            monkeypatch.setattr(knowledge_review, "REVIEW_FILE", path)
            yield row_one
    get_dalila_settings.cache_clear()


def exported_row_one():
    return next((e for e in data.list_knowledge_redacted().entries if e.id == 1), None)


def test_an_afi_agent_corrects_an_entry_and_undoes_it(world, monkeypatch):
    original = world
    before = exported_row_one()
    assert (before.question, before.answer) == (original.question, original.answer)

    agent, user = signed_in_client(app, monkeypatch, ["afi_agent"])        # no developer tooling: HTTP only
    created = agent.post("/dalila/knowledge/edits",
                         json={"entry_id": "1", "question": NEW_Q, "answer": NEW_A, "keywords": ["surface"]})
    assert created.status_code == 201
    edit_id = created.json()["edit_id"]

    corrected = exported_row_one()
    assert (corrected.question, corrected.answer, corrected.keywords) == (NEW_Q, NEW_A, "surface")
    assert corrected.content_sha256 != before.content_sha256

    undone = agent.post(f"/dalila/knowledge/edits/{edit_id}/undo")
    assert undone.status_code == 200
    assert exported_row_one() == before                                      # the old text is back, byte for byte

    events = audit.list_events("knowledge:1", module="dalila_data")
    assert sorted(e.action for e in events) == ["dalila_data.knowledge_edit.proposed",
                                                "dalila_data.knowledge_edit.undone"]
    assert {(e.actor, e.actor_kind) for e in events} == {(user.id, "user")}
    assert NEW_A not in " ".join(e.model_dump_json() for e in events)       # ids and lengths only, never the text
