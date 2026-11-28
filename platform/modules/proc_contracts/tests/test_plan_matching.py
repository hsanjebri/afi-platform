"""Annual plan vs tracking table (#52): synthetic objects, lots and plan lines only (fictional zones)."""
import math
from datetime import UTC, datetime

import pytest

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import LocationChange, PlanItem, PlanLinkChange, PlanLinkRejected
from modules.proc_contracts.plan_matching import (
    MIN_SIMILARITY, PLAN_STEP_TO_TRACKED, Line, Tracked, amount_gap, months_between, normalise, propose,
    purchase_kind, same_purchase, similarity, zone_key, zones_compatible,
)
from modules.proc_contracts.service import (
    PLAN_STEPS, decide_plan_link, match_plan, plan_link_history, set_tender_location,
)
from modules.proc_contracts.tests.helpers import d, lot

WORKS = "أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"
SUPERVISION = "مهمة إدارة و تنسيق و مراقبة أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"
STUDY = "دراسة تهيئة المنطقة الصناعية الربوة من ولاية السهل"
OFFICE = "اقتناء أثاث المكاتب بعنوان 2026"
PLANNED = {"prepare_specifications": "2026-02", "publish": "2026-03", "open_offers": "2026-04",
           "purchasing_commission": "2026-04", "send_to_markets_commission": "2026-05",
           "markets_commission_answer": "2026-06", "publish_results": "2026-06", "notify": "2026-06",
           "start_works": "2026-07"}


def item(n, obj, cost=None, kind="tender", planned=None):
    return PlanItem(id=f"{kind}-{n}", n=n, kind=kind, object=obj, estimated_cost_kdt=cost,
                    planned=PLANNED if planned is None else planned)


def plan_lines():
    return [item(1, "أشغال تهيئة المنطقة الصناعية النخيل 3", 9000),
            item(2, "مهمة إدارة و تنسيق و مراقبة أشغال تهيئة المنطقة الصناعية النخيل 03", 90),
            item(3, "دراسة تهيئة المنطقة الصناعية الربوة", 150),
            item(1, "دراسة مرورية للمنطقة الصناعية النخيل", 30, kind="consultation")]


# ---- normalisation and comparison -----------------------------------------------------
def test_normalise_unifies_letters_numbers_and_relaunch_markers():
    assert normalise("المنطقـة الصناعية الإرتياح 02 (للمرة الثانية)") == "المنطقه الصناعيه الارتياح 2"
    assert normalise("القصرين2 و القصرين3") == "القصرين 2 و القصرين 3"
    assert normalise("الڤلعة 1") == "الفلعه 1"
    assert normalise("اقتناء أثاث المكاتب للمرة الرابعة.") == "اقتناء اثاث المكاتب"
    assert normalise(None) == ""


@pytest.mark.parametrize("a, b, ok", [
    ("النخيل 03", "النخيل 3", True),
    ("النخيل", "النخيل 3", True),                 # one side has no number
    ("النخيل 2", "النخيل 3", False),              # numbers conflict
    ("الإرتياح", "الارتياح", True),               # hamza
    ("العقبة 1", "العقبة بإعتماد تكنولوجيا", True),
    ("بني زيتون", "بن زيتون", False),             # different spelling: left to a person
    ("الربوة", None, False),
    (None, None, True),                            # agency purchases: no zone on either side
])
def test_zones_compatible(a, b, ok):
    assert zones_compatible(a, b) is ok


def test_zone_key():
    assert zone_key("الكاف توسعة") == ("كاف", None)
    assert zone_key("القصرين2 و القصرين3") == ("قصرين", "2")
    assert zone_key("   ") is None


def test_purchase_kind_keeps_works_and_supervision_apart():
    assert purchase_kind(WORKS) == "works"
    assert purchase_kind(SUPERVISION) == "supervision"
    assert purchase_kind(STUDY) == "study"
    assert purchase_kind("انجاز محطة شمسية") == "works"
    assert purchase_kind(OFFICE) == "supplies_services"
    assert purchase_kind(None) == "supplies_services"


def test_similarity_bounds_and_relaunch():
    assert similarity(WORKS, WORKS) == 1.0
    assert similarity("", "") == 0.0 and similarity(WORKS, "") == 0.0
    assert 0 <= similarity(WORKS, OFFICE) < MIN_SIMILARITY
    assert same_purchase(OFFICE, OFFICE + " (للمرة الثانية)")
    assert not same_purchase("", "")


def test_amount_gap_and_months():
    assert amount_gap(9_000_000, 9000) == 0
    assert amount_gap(None, 9000) == math.inf and amount_gap(1, 0) == math.inf
    assert months_between("2026-03", "2026-05") == 2
    assert months_between("2026-11", "2027-01") == 2
    assert months_between("2026-05", "2026-03") == -2
    assert months_between(None, "2026-03") is None and months_between("bad", "2026-03") is None


def test_step_mapping_names_real_fields():
    assert set(PLAN_STEP_TO_TRACKED) <= set(PLAN_STEPS)
    assert set(PLAN_STEP_TO_TRACKED.values()) <= set(lot(1, "opened").model_fields)


# ---- propose (pure) ------------------------------------------------------------------
def tracked(n, obj, kind=None, zone=None, amount=None):
    return Tracked(n=n, object=obj, kind=kind or purchase_kind(obj), zone=zone, amount_tnd=amount)


def line(n, obj, zone=None, cost=None):
    return Line(n=n, object=obj, kind=purchase_kind(obj), zone=zone, estimate_kdt=cost)


def test_works_is_never_linked_to_its_supervision_line():
    lines = [line(2, SUPERVISION, "النخيل 03")]
    (p,) = propose([tracked(1, WORKS, zone="النخيل 03")], lines, {}).values()
    assert p.plan is None and p.reason == "no_plan_line_of_this_kind"


def test_reasons_for_unmatched():
    lines = [line(1, WORKS, "النخيل 03"), line(3, STUDY, "الربوة")]
    props = propose([tracked(10, OFFICE), tracked(11, "دراسة تهيئة المنطقة الصناعية الجبل", zone="الجبل"),
                     tracked(12, "دراسة نظام معلومات جغرافي للأراضي", kind="study", zone="الربوة")], lines, {})
    assert props[10].reason == "no_plan_line_of_this_kind"
    assert props[11].reason == "no_plan_line_in_this_zone"
    assert props[12].reason == "titles_too_different"


def test_one_line_per_tender_unless_relaunch():
    lines = [line(1, WORKS, "النخيل 03")]
    other = "أشغال تهيئة الطرقات بالمنطقة الصناعية النخيل 03"
    props = propose([tracked(1, WORKS, zone="النخيل 03"), tracked(2, other, zone="النخيل 03")], lines, {})
    assert props[1].plan == 1 and props[2].plan is None and props[2].reason == "plan_line_taken"
    relaunch = WORKS + " للمرة الثانية"
    props = propose([tracked(1, WORKS, zone="النخيل 03"), tracked(2, relaunch, zone="النخيل 03")], lines, {})
    assert props[1].plan == 1 and props[2].plan == 1


def test_a_line_taken_by_a_person_is_offered_only_to_a_relaunch():
    lines = [line(1, WORKS, "النخيل 03")]
    other = "أشغال تهيئة الطرقات بالمنطقة الصناعية النخيل 03"
    props = propose([tracked(2, other, zone="النخيل 03"), tracked(3, WORKS + " (للمرة الثالثة)", zone="النخيل 03")],
                    lines, {1: [WORKS]})
    assert props[2].plan is None and props[2].reason == "plan_line_taken"
    assert props[3].plan == 1


def test_amount_breaks_a_tie_then_line_number():
    lines = [line(1, WORKS, "النخيل 03", cost=100), line(2, WORKS, "النخيل 03", cost=9000)]
    (p,) = propose([tracked(1, WORKS, zone="النخيل 03", amount=8_900_000)], lines, {}).values()
    assert p.plan == 2
    (p,) = propose([tracked(1, WORKS, zone="النخيل 03")], lines, {}).values()
    assert p.plan == 1


def test_threshold_boundary(monkeypatch):
    import modules.proc_contracts.plan_matching as pm
    lines = [line(1, WORKS, "النخيل 03")]
    t = tracked(1, "أشغال تهيئة الطرقات والإنارة بالمنطقة الصناعية النخيل 03", zone="النخيل 03")
    score = similarity(t.object, WORKS)
    monkeypatch.setattr(pm, "MIN_SIMILARITY", score)
    assert propose([t], lines, {})[1].plan == 1            # at the threshold: kept
    monkeypatch.setattr(pm, "MIN_SIMILARITY", score + 0.001)
    assert propose([t], lines, {})[1].plan is None         # just above: left out


# ---- match_plan on the memory store -----------------------------------------------------
def repo():
    lots = [lot(1, "under_evaluation", lot_index=1, object=WORKS, kind="works", amount_tnd=4_000_000.0,
                tuneps_insertion=-200, opening=-150, sent_for_evaluation=-140),
            lot(1, "under_evaluation", lot_index=2, object=WORKS, kind="works", amount_tnd=5_000_000.0,
                tuneps_insertion=-200, opening=-149),
            lot(2, "opened", object=SUPERVISION, kind="supervision", opening=-30),
            lot(3, "not_launched", object=STUDY, kind="study"),
            lot(4, "opened", object=OFFICE, kind="supplies_services", opening=-10)]
    return InMemoryRepository(lots, plan_lines())


def by_n(report):
    return {m.n: m for m in report.tenders}


def test_report_links_lots_as_one_tender_and_lists_both_sides():
    report = match_plan(repo())
    m = by_n(report)
    assert [(n, x.plan_n, x.status) for n, x in sorted(m.items())] == [
        (1, 1, "proposed"), (2, 2, "proposed"), (3, 3, "proposed"), (4, None, "unmatched")]
    assert m[4].reason == "no_plan_line_of_this_kind" and m[4].steps == []
    assert report.unmatched_plan_lines == [] and report.consultations_excluded == 1
    assert report.to_decide == 4


def test_step_gaps_compare_planned_and_actual_months():
    m = by_n(match_plan(repo()))
    steps = {s.step: s for s in m[1].steps}
    assert [s.step for s in m[1].steps] == list(PLAN_STEPS)
    publish = steps["publish"]                       # AS_OF 2026-11-27 - 200 days = 2026-05-11
    assert (publish.tracked_step, publish.planned, publish.actual, publish.months_late) == (
        "tuneps_insertion", "2026-03", d(-200).strftime("%Y-%m"), 2)
    assert steps["open_offers"].actual == d(-150).strftime("%Y-%m")        # earliest of the two lots
    assert steps["purchasing_commission"].actual is None and steps["purchasing_commission"].months_late is None
    assert steps["notify"].tracked_step is None                              # AFI tracks no date for it


def test_unmatched_plan_line_is_reported():
    r = InMemoryRepository([lot(4, "opened", object=OFFICE, kind="supplies_services")], plan_lines())
    assert [x.plan_n for x in match_plan(r).unmatched_plan_lines] == [1, 2, 3]


def test_validated_zone_is_used_for_matching():
    r = InMemoryRepository([lot(5, "opened", object="أشغال تهيئة بالمنطقة الصناعية", kind="works")], plan_lines())
    assert by_n(match_plan(r))[5].reason == "no_plan_line_in_this_zone"
    set_tender_location(LocationChange(n=5, zone="النخيل 3", by="u1", confirmed=True), r)
    assert by_n(match_plan(r))[5].plan_n == 1


# ---- decisions ------------------------------------------------------------------------
def test_a_confirmed_link_is_not_asked_again_and_frees_nothing_else():
    r = repo()
    decide_plan_link(PlanLinkChange(n=1, plan_n=1, by="u1", confirmed=True), r)
    report = match_plan(r)
    m = by_n(report)
    assert m[1].status == "confirmed" and m[1].decided_by_person and m[1].steps
    assert report.to_decide == 3


def test_person_can_pick_another_line_or_say_none():
    r = repo()
    first = decide_plan_link(PlanLinkChange(n=3, plan_n=None, by="u1", confirmed=True, note="hors plan"), r)
    assert first.proposed_plan_n == 3
    m = by_n(match_plan(r))
    assert (m[3].status, m[3].reason, m[3].decided_by_person) == ("unmatched", "no_plan_line_confirmed", True)
    assert [x.plan_n for x in match_plan(r).unmatched_plan_lines] == [3]
    decide_plan_link(PlanLinkChange(n=3, plan_n=3, by="u2", confirmed=True), r)       # changed mind
    assert by_n(match_plan(r))[3].status == "confirmed"
    assert [(h.plan_n, h.decided_by) for h in plan_link_history(3, r)] == [(None, "u1"), (3, "u2")]


def test_reimport_keeps_decisions_and_only_new_tenders_are_to_decide():
    r = repo()
    for n, p in ((1, 1), (2, 2), (3, 3), (4, None)):
        decide_plan_link(PlanLinkChange(n=n, plan_n=p, by="u1", confirmed=True), r)
    assert match_plan(r).to_decide == 0
    r.replace_all(r.list_lots() + [lot(9, "published", object=WORKS + " للمرة الثانية", kind="works")], plan_lines())
    report = match_plan(r)
    assert report.to_decide == 1
    assert by_n(report)[9].plan_n == 1 and by_n(report)[9].status == "proposed"       # relaunch of tender 1


def test_decision_rules():
    r = repo()
    with pytest.raises(PlanLinkRejected, match="confirmed"):
        decide_plan_link(PlanLinkChange(n=1, plan_n=1, by="u1"), r)
    with pytest.raises(PlanLinkRejected, match="by est obligatoire"):
        decide_plan_link(PlanLinkChange(n=1, plan_n=1, by=" ", confirmed=True), r)
    with pytest.raises(PlanLinkRejected, match="inconnu"):
        decide_plan_link(PlanLinkChange(n=99, plan_n=1, by="u1", confirmed=True), r)
    with pytest.raises(PlanLinkRejected, match="ligne du plan inconnue"):
        decide_plan_link(PlanLinkChange(n=1, plan_n=77, by="u1", confirmed=True), r)
    with pytest.raises(PlanLinkRejected, match="note trop longue"):
        decide_plan_link(PlanLinkChange(n=1, plan_n=1, by="u1", confirmed=True, note="n" * 501), r)
    assert r.list_plan_links() == []
    saved = decide_plan_link(PlanLinkChange(n=1, plan_n=1, by="u1", confirmed=True, note="  ok  "), r,
                             now=datetime(2026, 11, 28, tzinfo=UTC))
    assert (saved.note, saved.decided_at.day) == ("ok", 28)
