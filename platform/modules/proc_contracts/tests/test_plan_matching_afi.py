"""Annual plan vs tracking table on AFI's real files (#52). Real-data only: skipped without AFI's files."""
import pytest

from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.service import match_plan

pytestmark = pytest.mark.afi_data


@pytest.fixture(scope="module")
def report(afi_real_data):
    return match_plan(JsonRepository(afi_real_data.clean_dir))


def test_counts_on_the_2026_files(report):
    """As of 27 Nov 2026: 38 tracked tenders, 26 plan tender lines, 5 consultations left out.
    25 tenders get a proposal; 13 do not (11 agency purchases absent from the plan, 2 for a person)."""
    by_status = {}
    for m in report.tenders:
        by_status.setdefault(m.status, []).append(m)
    assert len(report.tenders) == 38
    assert len(by_status["proposed"]) == 25
    assert len(by_status["unmatched"]) == 13
    assert sum(m.reason == "no_plan_line_of_this_kind" for m in by_status["unmatched"]) == 11
    assert len(report.unmatched_plan_lines) == 1
    assert report.consultations_excluded == 5
    assert report.to_decide == 38                      # the JSON store holds no decision


def test_each_plan_line_carries_one_tender_here(report):
    """No relaunch shares a plan line in the 2026 files, and no line is proposed twice."""
    lines = [m.plan_n for m in report.tenders if m.plan_n is not None]
    assert len(lines) == len(set(lines))


def test_works_and_supervision_never_cross(report, afi_real_data):
    from modules.proc_contracts.plan_matching import purchase_kind
    repo = JsonRepository(afi_real_data.clean_dir)
    plan = {p.n: p for p in repo.list_plan() if p.kind == "tender"}
    for m in report.tenders:
        if m.plan_n is not None:
            assert purchase_kind(plan[m.plan_n].object) == m.kind


def test_publication_gap_is_computed_for_every_published_proposal(report):
    for m in report.tenders:
        if m.status != "proposed":
            continue
        publish = next(s for s in m.steps if s.step == "publish")
        assert publish.planned is not None
        assert (publish.actual is None) == (publish.months_late is None)
