"""Integrity detectors: thresholds are invented round numbers injected into a copy of the catalogue, so a change
of a shipped value never decides a boundary test. The sample files are labelled simulé and invented."""
import ast
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from modules.proc_rules import citations, integrity
from modules.proc_rules.contract import (
    IntegrityEvidence, IntegrityPurchase, NotEvaluated, OfferAmounts, OfferCount, abnormally_low_offer_check,
    integrity_parameters, single_offer_check, split_purchase_check,
)
from modules.proc_rules.tests.helpers import catalogue_with, invented_corpus, real_catalogue, record

RID = "article_50_thresholds"
SPLIT, SINGLE, LOW = "integrity_split_purchase", "integrity_single_offer", "integrity_abnormally_low_offer"
FIXTURES = Path(__file__).parent / "fixtures"
INVENTED = {"works": {"min": 1000, "max": 5000}, "other_studies": {"min": 200, "max": 400}}


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()
    yield
    citations.clear_cache()


def cat_with(**bounds_inclusive):
    """The shipped catalogue with invented thresholds; with `lower`/`upper` the bounds are confirmed (active)."""
    if not bounds_inclusive:
        cat = real_catalogue()
        cat.thresholds["categories"] = INVENTED
        return cat
    cat = catalogue_with(RID, categories=INVENTED, bounds_inclusive=bounds_inclusive,
                         procedure_below_min="below_proc", procedure_above_max="above_proc")
    text_id, version = invented_corpus(["50"], version="v7")
    record(RID, cat, text_id, version)
    return cat


def purchase(n, estimate, category="works", nature="a", month=None, **kw):
    return IntegrityPurchase(id=f"plan-{n}", n=n, ref_kind="plan_line", category=category, nature_key=nature,
                             estimate_ttc=None if estimate is None else Decimal(str(estimate)),
                             planned_month=month, **kw)


def load(name):
    data = yaml.safe_load((FIXTURES / name).read_text(encoding="utf-8"))
    for rows in data.values():
        assert all(r["label"] == "simulé" for r in rows)
    clean = lambda rows: [{k: v for k, v in r.items() if k != "label"} for r in rows]  # noqa: E731
    return (
        [IntegrityPurchase(**r) for r in clean(data["purchases"])],
        [OfferCount(**r) for r in clean(data["offer_counts"])],
        [OfferAmounts(**r) for r in clean(data["offer_amounts"])],
    )


def run_all(name, cat):
    purchases, counts, amounts = load(name)
    return (split_purchase_check(purchases, cat), single_offer_check(counts, cat),
            abnormally_low_offer_check(amounts, cat))


# --- the sample files -------------------------------------------------------------------------------
def test_flagged_sample_raises_one_signal_per_rule():
    split, single, low = run_all("integrity_flagged.yaml", cat_with())
    assert [len(c.signals) for c in (split, single, low)] == [1, 1, 1]
    ev = split.signals[0].evidence
    assert (ev.signal, ev.threshold_name, ev.threshold_value, ev.compared_value) == \
        ("split_purchase", "article_50_min", "1000", "1150")
    assert [(m.ref, m.n, m.amount) for m in ev.members] == [("sample-plan-1", 1, "400"), ("sample-plan-2", 2, "450"),
                                                            ("sample-plan-3", 3, "300")]
    assert split.signals[0].subject_id == "sample-plan-1" and split.signals[0].due_hint.isoformat() == "2026-03-01"
    ev = single.signals[0].evidence
    assert (ev.signal, ev.threshold_name, ev.threshold_value, ev.compared_value) == \
        ("single_offer", "max_offers", "1", "1")
    assert [m.ref for m in ev.members] == ["sample-lot-1"]
    ev = low.signals[0].evidence
    assert (ev.signal, ev.threshold_name, ev.compared_value, ev.estimate, ev.offer_source) == \
        ("abnormally_low_offer", "min_ratio_to_estimate", "790", "1000", "contract_amount")
    assert Decimal(ev.threshold_value) == Decimal("800")
    assert [m.ref for m in ev.members] == ["sample-lot-2"]
    for c in (split, single, low):
        assert c.kind == "recommendation" and c.status == "to_confirm"
        assert "to_confirm" in c.signals[0].flags and not c.not_evaluated


def test_clean_sample_raises_none():
    for check in run_all("integrity_clean.yaml", cat_with()):
        assert check.signals == [] and check.not_evaluated == []


# --- split ------------------------------------------------------------------------------------------
def test_split_below_min_gives_nothing_and_above_gives_a_min_signal():
    assert split_purchase_check([purchase(1, 500), purchase(2, 499)], cat_with()).signals == []
    check = split_purchase_check([purchase(1, 500), purchase(2, 501)], cat_with())
    assert [s.evidence.threshold_name for s in check.signals] == ["article_50_min"]
    assert check.signals[0].evidence.compared_value == "1001"


def test_split_sum_on_min_is_flagged_while_inclusiveness_unconfirmed():
    check = split_purchase_check([purchase(1, 500), purchase(2, 500)], cat_with())
    assert len(check.signals) == 1
    assert "at_boundary_inclusivity_to_confirm" in check.signals[0].flags


def test_split_sum_on_min_with_confirmed_exclusive_lower_bound_gives_nothing():
    cat = cat_with(lower=False, upper=False)
    assert split_purchase_check([purchase(1, 500), purchase(2, 500)], cat).signals == []
    inclusive = cat_with(lower=True, upper=True)
    assert len(split_purchase_check([purchase(1, 500), purchase(2, 500)], inclusive).signals) == 1


def test_purchase_exactly_at_min_is_not_a_member():
    # 1000 reaches the minimum alone: only the two smaller ones are tested together
    check = split_purchase_check([purchase(1, 1000), purchase(2, 300), purchase(3, 300)], cat_with())
    assert check.signals == []
    check = split_purchase_check([purchase(1, 1000), purchase(2, 600), purchase(3, 600)], cat_with())
    ev = check.signals[0].evidence
    assert ev.threshold_name == "article_50_min" and [m.n for m in ev.members] == [2, 3]


def test_one_member_alone_gives_nothing():
    assert split_purchase_check([purchase(1, 999)], cat_with()).signals == []
    assert split_purchase_check([purchase(1, 4999)], cat_with()).signals == []


def test_split_max_boundaries():
    cat = cat_with()
    below = split_purchase_check([purchase(1, 2000), purchase(2, 2999)], cat)
    assert below.signals == []  # 4999 stays under the max; both are above the min, so no min group either
    above = split_purchase_check([purchase(1, 2000), purchase(2, 3001)], cat)
    assert [s.evidence.threshold_name for s in above.signals] == ["article_50_max"]
    assert above.signals[0].evidence.threshold_value == "5000" and above.signals[0].evidence.compared_value == "5001"
    on_bound = split_purchase_check([purchase(1, 2000), purchase(2, 3000)], cat)
    assert [s.evidence.threshold_name for s in on_bound.signals] == ["article_50_max"]
    assert "at_boundary_inclusivity_to_confirm" in on_bound.signals[0].flags
    pair = [purchase(1, 2000), purchase(2, 3000)]
    assert split_purchase_check(pair, cat_with(lower=True, upper=True)).signals == []  # the bound is inside the range
    exclusive = split_purchase_check(pair, cat_with(lower=True, upper=False)).signals
    assert [s.evidence.threshold_name for s in exclusive] == ["article_50_max"]
    assert "at_boundary_inclusivity_to_confirm" not in exclusive[0].flags
    assert split_purchase_check([purchase(1, 5000), purchase(2, 10)], cat).signals == []  # at max: not a member


def test_group_crossing_both_gives_one_max_signal_and_no_min_signal():
    check = split_purchase_check([purchase(1, 900), purchase(2, 900), purchase(3, 4000)], cat_with())
    assert [s.evidence.threshold_name for s in check.signals] == ["article_50_max"]
    assert [m.n for m in check.signals[0].evidence.members] == [1, 2, 3]


def test_split_groups_by_category_and_nature():
    cat = cat_with()
    assert split_purchase_check([purchase(1, 600), purchase(2, 600, category="other_studies")], cat).signals == []
    assert split_purchase_check([purchase(1, 600), purchase(2, 600, nature="b")], cat).signals == []
    assert len(split_purchase_check([purchase(1, 150), purchase(2, 150, nature="b"),
                                     purchase(3, 150, category="other_studies"),
                                     purchase(4, 150, category="other_studies")], cat).signals) == 1


def test_split_reports_unknown_category_and_missing_estimate():
    cat = cat_with()
    check = split_purchase_check([purchase(1, 600, category=None), purchase(2, None), purchase(3, 0),
                                  purchase(4, 600, category="not_a_category"), purchase(5, 600)], cat)
    assert {(n.subject_id, n.reason) for n in check.not_evaluated} == {
        ("plan-1", "category_unknown"), ("plan-2", "no_estimate"), ("plan-3", "no_estimate"),
        ("plan-4", "category_unknown")}
    assert check.signals == []


def test_split_anchor_is_the_earliest_member_then_lowest_number():
    members = [purchase(7, 600, month="2026-05"), purchase(5, 600, month="2026-02"), purchase(3, 600, month="2026-02")]
    signal = split_purchase_check(members, cat_with()).signals[0]
    assert (signal.subject_id, signal.n, signal.due_hint.isoformat()) == ("plan-3", 3, "2026-02-01")
    undated = split_purchase_check([purchase(9, 600), purchase(8, 600)], cat_with()).signals[0]
    assert (undated.subject_id, undated.due_hint) == ("plan-8", None)


def test_split_status_follows_article_50_and_cites_only_when_active():
    pair = [purchase(1, 600), purchase(2, 600)]
    pending = split_purchase_check(pair, cat_with()).signals[0]
    assert pending.status == "to_confirm" and "to_confirm" in pending.flags
    assert pending.evidence.threshold_rule_id == RID
    assert pending.evidence.article is None and pending.evidence.version is None
    cited = split_purchase_check(pair, cat_with(lower=True, upper=True)).signals[0]
    assert cited.status == "to_confirm"  # the integrity rule itself stays to confirm: the stricter one wins
    assert cited.evidence.article == "50" and cited.evidence.version == "v7"


def test_stricter_status_wins_when_article_50_is_to_confirm():
    cat = cat_with()                                  # article 50 not confirmed: to_confirm
    assert citations.citation_state(RID, cat).status == "to_confirm"
    cat.integrity[SPLIT]["status"] = "active"
    signal = split_purchase_check([purchase(1, 600), purchase(2, 600)], cat).signals[0]
    assert signal.status == "to_confirm" and "to_confirm" in signal.flags
    assert signal.evidence.article is None and signal.evidence.version is None


def test_category_from_title_flag_is_carried():
    signal = split_purchase_check([purchase(1, 600, category_from_title=True), purchase(2, 600)], cat_with()).signals[0]
    assert "category_from_title" in signal.flags


# --- single offer -----------------------------------------------------------------------------------
def count(lot, nature, received):
    return OfferCount(lot_id=lot, n=1, nature=nature, offers_received=received)


def test_single_offer_cases():
    cat = cat_with()
    check = single_offer_check([count("l1", "ordinary", 1), count("l2", "ordinary", 0), count("l3", "ordinary", 2),
                                count("l4", "simplified", None), count("l5", "other", 1), count("l6", None, 1)], cat)
    assert [s.subject_id for s in check.signals] == ["l1"]
    assert {(n.subject_id, n.reason) for n in check.not_evaluated} == {
        ("l4", "offer_count_unknown"), ("l5", "not_competitive"), ("l6", "procedure_unknown")}


def test_single_offer_threshold_comes_from_the_catalogue():
    cat = cat_with()
    cat.integrity[SINGLE]["max_offers"] = 2
    check = single_offer_check([count("l1", "ordinary", 1), count("l2", "framework", 2)], cat)
    assert [s.subject_id for s in check.signals] == ["l2"]
    assert check.signals[0].evidence.threshold_value == "2"


# --- abnormally low ---------------------------------------------------------------------------------
def amounts(estimate, offers, subject="s1"):
    return OfferAmounts(subject_id=subject, n=1, ref_kind="lot", estimate=estimate and Decimal(str(estimate)),
                        offers=[Decimal(str(o)) for o in offers])


@pytest.mark.parametrize("offer, flagged", [("799.999", True), ("800", False), ("801", False)])
def test_low_offer_boundary(offer, flagged):
    check = abnormally_low_offer_check([amounts(1000, [offer])], cat_with())
    assert len(check.signals) == (1 if flagged else 0)
    if flagged:
        assert check.signals[0].evidence.compared_value == "799.999"


def test_low_offer_two_below_gives_one_signal_on_the_lowest_with_the_count():
    check = abnormally_low_offer_check([amounts(1000, [700, 500, 900])], cat_with())
    assert len(check.signals) == 1
    ev = check.signals[0].evidence
    assert ev.compared_value == "500" and ev.formula.startswith("2 offre(s) sur 3")


def test_low_offer_missing_inputs_are_reported():
    check = abnormally_low_offer_check([amounts(None, [100], "a"), amounts(0, [100], "b"), amounts(1000, [], "c")],
                                       cat_with())
    assert {(n.subject_id, n.reason) for n in check.not_evaluated} == {
        ("a", "no_confirmed_estimate"), ("b", "no_confirmed_estimate"), ("c", "no_offer_amount")}
    assert check.signals == []


# --- status, validity, privacy ----------------------------------------------------------------------
def _run_each(cat):
    return (split_purchase_check([purchase(1, 600), purchase(2, 600)], cat),
            single_offer_check([count("l1", "ordinary", 1)], cat),
            abnormally_low_offer_check([amounts(1000, [100])], cat))


def test_inactive_rule_evaluates_nothing():
    for rule_id, subject in ((SPLIT, "plan-1"), (SINGLE, "l1"), (LOW, "s1")):
        cat = cat_with()
        cat.integrity[rule_id]["status"] = "inactive_until_afi_note"
        check = {SPLIT: _run_each(cat)[0], SINGLE: _run_each(cat)[1], LOW: _run_each(cat)[2]}[rule_id]
        assert check.signals == [] and check.status == "inactive"
        assert subject in {n.subject_id for n in check.not_evaluated}
        assert {n.reason for n in check.not_evaluated} == {"rule_inactive"}


def test_inactive_article_50_stops_the_split_rule():
    cat = cat_with()
    cat.thresholds["status"] = "inactive_until_afi_note"
    check = split_purchase_check([purchase(1, 600), purchase(2, 600)], cat)
    assert check.signals == [] and {n.reason for n in check.not_evaluated} == {"rule_inactive"}


@pytest.mark.parametrize("rule_id, bad", [
    (SPLIT, {"kind": "legal"}), (SPLIT, {"citation": {"text": "decree", "article": "50"}}),
    (SPLIT, {"min_members": 1}), (SPLIT, {"same_nature_min_similarity": 0}),
    (SINGLE, {"kind": "legal"}), (SINGLE, {"citation": {"text": "decree", "article": "50"}}),
    (SINGLE, {"max_offers": 0}), (SINGLE, {"competitive_natures": []}),
    (LOW, {"kind": "legal"}), (LOW, {"citation": {"text": "decree", "article": "50"}}),
    (LOW, {"min_ratio_to_estimate": 1.5}), (LOW, {"min_ratio_to_estimate": 0}),
])
def test_invalid_entry_evaluates_nothing(rule_id, bad):
    cat = cat_with()
    cat.integrity[rule_id].update({"status": "active", **bad})  # even an entry that claims to be active
    check = {SPLIT: _run_each(cat)[0], SINGLE: _run_each(cat)[1], LOW: _run_each(cat)[2]}[rule_id]
    assert check.signals == [] and check.not_evaluated
    assert {n.reason for n in check.not_evaluated} == {"rule_invalid"} and check.status != "active"
    assert integrity_parameters(cat)[rule_id] == {}


def test_missing_entry_and_missing_parameter_evaluate_nothing():
    cat = cat_with()
    cat.data["integrity"] = [e for e in cat.data["integrity"] if e["id"] != SINGLE]
    del cat.integrity[LOW]["min_ratio_to_estimate"]
    _, single, low = _run_each(cat)
    assert single.signals == [] and {n.reason for n in single.not_evaluated} == {"rule_invalid"}
    assert low.signals == [] and {n.reason for n in low.not_evaluated} == {"rule_invalid"}


def test_integrity_parameters_reads_the_catalogue():
    params = integrity_parameters(cat_with())
    assert params[SPLIT]["min_members"] == 2 and params[SINGLE]["max_offers"] == 1
    assert params[LOW]["min_ratio_to_estimate"] == 0.80 and "status" not in params[LOW]


def test_inputs_reject_bidder_and_title_fields():
    with pytest.raises(ValidationError):
        IntegrityPurchase(id="p", n=1, ref_kind="plan_line", nature_key="a", object="Titre inventé")
    with pytest.raises(ValidationError):
        OfferCount(lot_id="l", n=1, awardee="Soumissionnaire inventé")
    with pytest.raises(ValidationError):
        OfferAmounts(subject_id="s", n=1, ref_kind="lot", bidder="Soumissionnaire inventé")
    with pytest.raises(ValidationError):
        IntegrityEvidence(signal="single_offer", threshold_name="max_offers", threshold_value="1",
                          compared_value="1", formula="x", title="Titre inventé")


def test_estimate_not_per_lot_is_a_valid_reason():
    entry = NotEvaluated(rule_id=LOW, subject_id="7.1", reason="estimate_not_per_lot")
    assert entry.reason == "estimate_not_per_lot"
    with pytest.raises(ValidationError):
        NotEvaluated(rule_id=LOW, subject_id="7.1", reason="invented_reason")


def test_integrity_module_imports_no_model():
    tree = ast.parse(Path(integrity.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {part for a in node.names for part in a.name.split(".")}
        elif isinstance(node, ast.ImportFrom):
            names |= set((node.module or "").split(".")) | {a.name for a in node.names}
    assert not names & {"inference", "agent", "httpx", "requests"}
