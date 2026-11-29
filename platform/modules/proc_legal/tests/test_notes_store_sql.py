"""Internal notes and amendment links on PostgreSQL: round trip, newest revision wins, append-only triggers, the
not-migrated error. Fictitious values only."""
import uuid
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_legal.adapters.notes_sql import SqlNoteStore
from modules.proc_legal.contract import AmendmentLink, InternalNote

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


def note(note_id: str, **over) -> InternalNote:
    base = dict(note_id=note_id, title="Note fictive (invente)", recorded_by="Personne Inventee")
    base.update(over)
    return InternalNote(**base)


def link(text_id: str, **over) -> AmendmentLink:
    base = dict(text_id=text_id, from_version="v1", to_version="v2", kind="amends", recorded_by="Personne Inventee")
    base.update(over)
    return AmendmentLink(**base)


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def s(engine):
    return SqlNoteStore(engine)


def test_note_revisions_newest_wins(s):
    nid = "n-" + uuid.uuid4().hex[:8]
    first = s.add_note(note(nid))
    assert first.status == "awaiting" and first.revision is not None and first.recorded_at is not None
    second = s.add_note(note(nid, received_on=date(2020, 1, 1), text_hash="a" * 64))
    assert second.revision > first.revision and second.status == "received"
    assert s.latest_note(nid) == second
    assert s.list_notes() == [second]
    assert s.latest_note("absent") is None


def test_links_round_trip_by_text(s):
    a, b = "t-" + uuid.uuid4().hex[:8], "t-" + uuid.uuid4().hex[:8]
    one = s.add_amendment(link(a))
    two = s.add_amendment(link(b, kind="repeals"))
    assert one.link_id is not None and two.link_id > one.link_id and one.at is not None
    assert s.amendments(a) == [one] and s.amendments(b) == [two]
    assert s.amendments() == [one, two]


@pytest.mark.parametrize("statement", [
    "UPDATE proc_legal.internal_notes SET title = 'Autre'",
    "DELETE FROM proc_legal.internal_notes",
    "TRUNCATE proc_legal.internal_notes",
    "UPDATE proc_legal.amendment_links SET kind = 'repeals'",
    "DELETE FROM proc_legal.amendment_links",
    "TRUNCATE proc_legal.amendment_links",
])
def test_refuses_update_delete_truncate(s, engine, statement):
    s.add_note(note("n-" + uuid.uuid4().hex[:8]))
    s.add_amendment(link("t-" + uuid.uuid4().hex[:8]))
    with pytest.raises(DBAPIError, match="immutable"):
        with engine.begin() as conn:
            conn.execute(text(statement))


def test_not_migrated_raises_a_clear_error():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            with pytest.raises(RuntimeError, match="not migrated"):
                SqlNoteStore(eng).list_notes()
            with pytest.raises(RuntimeError, match="not migrated"):
                SqlNoteStore(eng).add_amendment(link("t-x"))
        finally:
            eng.dispose()
