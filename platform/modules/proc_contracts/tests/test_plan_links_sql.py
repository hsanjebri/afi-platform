"""Plan links on PostgreSQL (#52): migrated temporary database, synthetic lots and plan lines only."""
import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts.adapters.sql import SqlRepository
from modules.proc_contracts.contract import PlanItem, PlanLinkChange
from modules.proc_contracts.service import decide_plan_link, match_plan, plan_link_history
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


def plan():
    return [PlanItem(id="tender-1", n=1, kind="tender", object="أشغال تهيئة المنطقة الصناعية النخيل 3",
                     estimated_cost_kdt=9000, planned={"publish": "2026-03"})]


def test_decisions_survive_a_reimport_with_history(engine):
    SqlRepository(engine).replace_all([lot(1, "opened", object=WORKS, kind="works", tuneps_insertion=-200)], plan())
    assert match_plan(SqlRepository(engine)).tenders[0].status == "proposed"
    first = decide_plan_link(PlanLinkChange(n=1, plan_n=None, by="u1", confirmed=True), SqlRepository(engine))
    decide_plan_link(PlanLinkChange(n=1, plan_n=1, by="u2", confirmed=True, note="vérifié"), SqlRepository(engine))
    SqlRepository(engine).replace_all([lot(1, "under_evaluation", object=WORKS, kind="works", tuneps_insertion=-200)],
                                      plan())                                  # re-import
    (m,) = match_plan(SqlRepository(engine)).tenders                          # fresh adapter
    assert (m.plan_n, m.status, m.decided_by_person) == (1, "confirmed", True)
    history = plan_link_history(1, SqlRepository(engine))
    assert [(h.id, h.plan_n, h.proposed_plan_n, h.decided_by) for h in history] == [
        (first.id, None, 1, "u1"), (first.id + 1, 1, None, "u2")]
    assert history[1].decided_at.tzinfo is not None and history[1].note == "vérifié"
