"""Tender location on PostgreSQL (#51): migrated temporary database, synthetic lots only."""
import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts.adapters.sql import SqlRepository
from modules.proc_contracts.contract import LocationChange
from modules.proc_contracts.service import list_tenders, location_history, set_tender_location
from modules.proc_contracts.tests.helpers import lot

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

WORKS = "أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def test_validation_survives_a_reimport_and_keeps_its_history(engine):
    SqlRepository(engine).replace_all([lot(1, "opened", lot_index=1, object=WORKS),
                                       lot(1, "opened", lot_index=2, object=WORKS)], [])
    first = set_tender_location(LocationChange(n=1, zone="النخيل 3", by="u1", confirmed=True), SqlRepository(engine))
    set_tender_location(LocationChange(n=1, zone="النخيل 3", directorate="الإدارة الفنية", by="u2", confirmed=True,
                                       note="corrigé"), SqlRepository(engine))
    SqlRepository(engine).replace_all([lot(1, "under_evaluation", lot_index=1, object=WORKS),
                                       lot(1, "under_evaluation", lot_index=2, object=WORKS)], [])  # re-import

    lots = list_tenders(repo=SqlRepository(engine))           # a fresh adapter, as a new process would
    assert [(t.id, t.zone, t.directorate, t.location_status) for t in lots] == [
        ("1.1", "النخيل 3", "الإدارة الفنية", "validated"), ("1.2", "النخيل 3", "الإدارة الفنية", "validated")]
    history = location_history(1, SqlRepository(engine))
    assert [(h.id, h.validated_by, h.note) for h in history] == [(first.id, "u1", None), (first.id + 1, "u2", "corrigé")]
    assert history[0].validated_at.tzinfo is not None and history[0].proposed_governorate == "الواحة"


def test_location_fields_are_not_stored_on_the_lot(engine):
    """Lots read through list_tenders carry location fields; writing them back must not need columns."""
    repo = SqlRepository(engine)
    repo.replace_all([lot(2, "opened", object=WORKS)], [])
    (filled,) = list_tenders(repo=repo)
    assert filled.location_status == "proposed"
    repo.replace_all([filled], [])                           # a filled-in lot written back
    assert repo.list_lots()[0].location_status == "none"     # stored lots never hold a location
