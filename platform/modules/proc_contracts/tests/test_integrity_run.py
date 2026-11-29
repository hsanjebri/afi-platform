"""Integrity inputs built from the store (memory repo): invented lots, plan lines and thresholds only. The
thresholds are invented round numbers written to a temporary catalogue, so a change of a shipped value cannot
decide a test. No model, no bus event."""
import ast
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from kernel.config import get_settings
from modules.proc_contracts import integrity as integrity_module
from modules.proc_contracts import plan_matching as pm
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import IntegrityRun, PlanItem, PlanLinkDecision
from modules.proc_contracts.integrity import integrity_run
from modules.proc_contracts.tests.helpers import AS_OF, lot

INVENTED = {"works": {"min": 1000, "max": 5000}, "it_telecom_studies_and_supplies": {"min": 1000, "max": 5000},
            "other_supplies_and_services": {"min": 1000, "max": 5000}, "other_studies": {"min": 1000, "max": 5000}}
SPLIT, SINGLE, LOW = "integrity_split_purchase", "integrity_single_offer", "integrity_abnormally_low_offer"
WORKS = "أشغال"                 # makes purchase_kind read "works"
SUPERVISION = "مهمة إدارة"      # makes purchase_kind read "supervision"
SIMILAR = [f"{WORKS} alpha bravo charlie {i}" for i in (1, 2, 3)]
FAR = [f"{WORKS} abcd efgh ijkl mnop", f"{WORKS} qqqqqqqq rrrrrr ssss tttt uuuu vvvv wwww"]


@pytest.fixture(autouse=True)
def invented_thresholds(tmp_path, monkeypatch):
    data = yaml.safe_load(get_settings().rules_path.read_text(encoding="utf-8"))
    data["simplified_procedure_thresholds"]["categories"] = INVENTED
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(path))
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def line(n, obj, kdt=0.4, kind="consultation", month="2026-03"):
    return PlanItem(id=f"{kind}-{n}", n=n, kind=kind, object=obj, estimated_cost_kdt=kdt,
                    planned={"launch": month} if month else {})


def run(lots=(), plan=(), links=()) -> tuple[IntegrityRun, InMemoryRepository]:
    repo = InMemoryRepository(list(lots), list(plan))
    for n, plan_n in links:
        repo.add_plan_link(PlanLinkDecision(n=n, plan_n=plan_n, decided_by="tester", decided_at=datetime(2026, 1, 1)))
    return integrity_run(AS_OF, repo), repo


def cov(result, rule_id):
    return next(c for c in result.coverage if c.rule_id == rule_id)


def tender(n, status="signed", amount=None, obj="synthetic purchase", index=None, **kw):
    amount_tnd = None if amount is None else float(amount)
    return lot(n, status, lot_index=index, opening=-100, nature="ordinary", amount_tnd=amount_tnd, object=obj,
               awardee=f"Invented Awardee {n}", **kw)


# ---- split purchase ----------------------------------------------------------------------------------------
def test_split_alert_anchored_on_earliest_planned_line():
    plan = [line(3, SIMILAR[2], month="2026-05"), line(1, SIMILAR[0], month="2026-04"),
            line(2, SIMILAR[1], month="2026-03")]
    result, _ = run(plan=plan)
    [alert] = [a for a in result.alerts if a.milestone == "integrity_split_min"]
    assert (alert.lot_id, alert.n, alert.lot_label) == ("consultation-2", 2, "Plan, ligne 2")
    assert alert.family == "integrity" and alert.level == "reminder" and alert.audience == ["director_general"]
    assert alert.rule_id == SPLIT and alert.kind == "recommendation"
    assert {"category_from_title", "estimate_basis_to_confirm", "to_confirm"} <= set(alert.flags)
    assert (alert.due, alert.days_left) == (datetime(2026, 3, 1).date(), -(AS_OF - datetime(2026, 3, 1).date()).days)
    assert alert.evidence.threshold_value == "1000" and alert.evidence.compared_value == "1200"
    assert [m.ref for m in alert.evidence.members] == ["consultation-2", "consultation-1", "consultation-3"]


def test_dissimilar_titles_give_no_split_alert():
    assert pm.similarity(*FAR) < 0.4
    result, _ = run(plan=[line(1, FAR[0], 0.6), line(2, FAR[1], 0.6)])
    assert result.alerts == []
    assert cov(result, SPLIT).evaluated == 2 and cov(result, SPLIT).signals == 0


def test_supervision_and_missing_estimate_are_counted():
    plan = [line(1, f"{SUPERVISION} alpha"), line(2, f"{WORKS} alpha", kdt=None), line(3, f"{WORKS} beta", kdt=0),
            line(4, f"{WORKS} gamma", kdt=0.4)]
    result, _ = run(plan=plan)
    c = cov(result, SPLIT)
    assert c.not_evaluated == {"category_unknown": 1, "no_estimate": 2}
    assert (c.evaluated, c.signals) == (1, 0) and result.alerts == []


def test_a_line_with_no_planned_month_is_reported_when_the_plan_spans_years():
    plan = [line(1, SIMILAR[0], month="2026-03"), line(2, SIMILAR[1], month="2027-03"), line(3, SIMILAR[2], month=None)]
    result, _ = run(plan=plan)
    c = cov(result, SPLIT)
    assert c.not_evaluated == {"no_planned_month": 1} and c.evaluated == 2
    assert result.alerts == []          # one line per year: no group of two, and the undated line is not grouped
    one_year, _ = run(plan=[line(1, SIMILAR[0]), line(2, SIMILAR[1]), line(3, SIMILAR[2], month=None)])
    assert len(one_year.alerts) == 1 and cov(one_year, SPLIT).not_evaluated == {}


# ---- single offer ------------------------------------------------------------------------------------------
def test_every_opened_lot_is_counted_offer_count_unknown():
    lots = [tender(1), tender(2, "opened", index=1), tender(2, "opened", index=2),
            lot(9, "not_launched", nature="ordinary")]
    result, _ = run(lots=lots)
    c = cov(result, SINGLE)
    assert c.not_evaluated == {"offer_count_unknown": 3} and (c.evaluated, c.signals) == (0, 0)
    assert [a for a in result.alerts if a.milestone == "integrity_single_offer"] == []


# ---- abnormally low offer ----------------------------------------------------------------------------------
LOW_PLAN = [line(1, "plan line one", kdt=100, kind="tender")]     # estimate 100000 TND


def test_confirmed_link_and_signed_lots_below_ratio_give_one_alert():
    lots = [tender(7, amount=30000, index=1), tender(7, "approved_waiting_signature", amount=49999.99, index=2)]
    result, _ = run(lots=lots, plan=LOW_PLAN, links=[(7, 1)])
    [alert] = result.alerts
    assert alert.milestone == "integrity_low_offer" and alert.lot_id == "7.1" and alert.lot_label == "AO 7, lot 1"
    assert alert.evidence.offer_source == "contract_amount" and alert.evidence.estimate == "100000"
    assert (alert.evidence.threshold_value, alert.evidence.compared_value) == ("80000", "79999.99")
    assert "amount_basis_to_confirm" in alert.flags and "to_confirm" in alert.flags
    assert cov(result, LOW).signals == 1


def test_exactly_at_the_ratio_gives_none():
    result, _ = run(lots=[tender(7, amount=80000)], plan=LOW_PLAN, links=[(7, 1)])
    assert result.alerts == [] and cov(result, LOW).evaluated == 1


def test_low_offer_reasons():
    plan = [line(n, f"plan line {n}", kdt=100, kind="tender") for n in (1, 2, 3, 4, 5, 6)]
    lots = [
        tender(1, amount=10000),                              # link only proposed: no person decided
        tender(2, amount=None),                               # confirmed, no amount
        tender(3, amount=10000), tender(4, amount=10000),     # both carry plan line 3
        tender(5, "unsuccessful", amount=None),               # confirmed, unsuccessful
        tender(6, "under_evaluation"),                        # confirmed, nothing signed yet
        tender(8, amount=10000),                              # confirmed to a plan line that does not exist
    ]
    result, _ = run(lots=lots, plan=plan, links=[(2, 2), (3, 3), (4, 3), (5, 5), (6, 6), (8, 99)])
    c = cov(result, LOW)
    assert c.not_evaluated == {"no_confirmed_estimate": 2, "no_offer_amount": 2, "estimate_shared": 2,
                               "lot_unsuccessful": 1}
    assert c.signals == 0 and c.evaluated == 0 and result.alerts == []


def test_proposed_link_gives_no_confirmed_estimate():
    obj = f"{WORKS} alpha bravo charlie 1"
    plan = [line(1, obj, kdt=100, kind="tender")]
    lots = [tender(7, amount=10000, obj=obj)]
    assert pm.similarity(obj, obj) >= 0.4
    from modules.proc_contracts import service
    [match] = service.match_plan(InMemoryRepository(lots, plan)).tenders
    assert (match.status, match.decided_by_person, match.plan_n) == ("proposed", False, 1)
    result, _ = run(lots=lots, plan=plan)                    # no link decision: the proposal is not a person's word
    assert result.alerts == [] and cov(result, LOW).signals == 0
    assert cov(result, LOW).not_evaluated == {"no_confirmed_estimate": 1}


def test_a_partial_sum_is_never_compared():
    lots = [tender(7, amount=1000, index=1), tender(7, "unsuccessful", amount=None, index=2)]
    result, _ = run(lots=lots, plan=LOW_PLAN, links=[(7, 1)])
    assert result.alerts == [] and cov(result, LOW).not_evaluated == {"lot_unsuccessful": 1}


# ---- privacy, coverage, determinism ------------------------------------------------------------------------
def fixture_world():
    plan = [line(1, SIMILAR[0]), line(2, SIMILAR[1]), line(3, SIMILAR[2]), line(4, f"{SUPERVISION} x"),
            line(5, "tender line five", kdt=None, kind="tender"), line(6, "tender line six", kdt=100, kind="tender")]
    lots = [tender(6, amount=1000, obj="Invented object six"), tender(11, "opened", obj="Invented object eleven"),
            tender(12, "opened", index=1), tender(12, "opened", index=2), lot(13, "not_launched")]
    return lots, plan, [(6, 6)]


def test_alerts_never_carry_object_or_awardee():
    lots, plan, links = fixture_world()
    result, _ = run(lots, plan, links)
    assert len(result.alerts) == 2          # a split signal and a low offer: the test is not vacuous
    secrets = {x for x in [*(l.object for l in lots), *(l.awardee for l in lots), *(p.object for p in plan)] if x}
    dumped = result.model_dump(mode="json")

    def values(node):
        if isinstance(node, dict):
            for v in node.values():
                yield from values(v)
        elif isinstance(node, list):
            for v in node:
                yield from values(v)
        else:
            yield node

    texts = [v for v in values(dumped) if isinstance(v, str)]
    assert not secrets & set(texts)
    assert not any(s in t for s in secrets for t in texts)


def test_coverage_counts_every_subject_passed_in():
    lots, plan, links = fixture_world()
    result, repo = run(lots, plan, links)
    from modules.proc_contracts import service
    opened = sum(1 for x in lots if x.opening is not None)
    tenders = len(service.match_plan(repo).tenders)
    expected = {SPLIT: len(plan), SINGLE: opened, LOW: tenders}
    assert [c.rule_id for c in result.coverage] == [SPLIT, SINGLE, LOW]
    for c in result.coverage:
        assert c.evaluated + sum(c.not_evaluated.values()) == expected[c.rule_id]
        assert c.kind == "recommendation" and c.status == "to_confirm"
    assert cov(result, SPLIT).not_evaluated == {"category_unknown": 1, "no_estimate": 1}


def test_two_runs_give_equal_sorted_lists():
    lots, plan, links = fixture_world()
    first, _ = run(lots, plan, links)
    second, _ = run(lots, plan, links)
    assert first == second
    keys = [(a.milestone, a.n, a.lot_id) for a in first.alerts]
    assert keys == sorted(keys)


def test_empty_store_gives_zero_coverage_and_no_error():
    result, _ = run()
    assert result.alerts == []
    assert [(c.evaluated, c.signals, c.not_evaluated) for c in result.coverage] == [(0, 0, {})] * 3


def test_integrity_builder_imports_no_model():
    tree = ast.parse(Path(integrity_module.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for banned in ("inference", "agent", "httpx", "requests"):
        assert not any(m == banned or m.startswith(f"{banned}.") or f".{banned}" in m for m in imported), banned
