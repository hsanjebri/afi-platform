from datetime import date
from decimal import Decimal

from kernel.results import RuleResult
from modules.proc_evaluation.service import build_table
from modules.proc_evaluation.tests.helpers import OPENING, bid, lot, screening, session, three

AS_OF = date(2026, 4, 1)


def table(entries, scr=None, target=None, the_lot=None, as_of=AS_OF):
    return build_table(the_lot or lot(), entries, scr or screening(), target, as_of)


def codes(flags):
    return [f.code for f in flags]


def test_rows_follow_receipt_order_not_amount():
    desc = table(three("300000.000", "200000.000", "100000.000"))
    asc = table(three("100000.000", "200000.000", "300000.000"))
    assert [r.bidder for r in desc.offers] == [r.bidder for r in asc.offers] == [
        "Soumissionnaire A", "Soumissionnaire B", "Soumissionnaire C"]
    assert [r.position for r in desc.offers] == [1, 2, 3]
    later = [bid(1, "Soumissionnaire A", "1.000", on=date(2026, 3, 9)), bid(2, "Soumissionnaire B", "9.000", on=date(2026, 3, 8))]
    assert [r.bidder for r in table(later).offers] == ["Soumissionnaire B", "Soumissionnaire A"]


def test_abnormally_low_boundary():
    ok = table(three("80000.000", "100000.000", "100000.000"))
    assert "abnormally_low_screen" not in codes(ok.offers[0].flags)
    low = table(three("79999.999", "100000.000", "100000.000"))
    assert "abnormally_low_screen" in codes(low.offers[0].flags)


def test_far_above_boundary():
    ok = table(three("120000.000", "100000.000", "100000.000"))
    assert "far_above_screen" not in codes(ok.offers[0].flags)
    high = table(three("120000.001", "100000.000", "100000.000"))
    assert "far_above_screen" in codes(high.offers[0].flags)


def test_screen_needs_min_offers():
    two = table(three("10000.000", "100000.000", "1.000")[:2])
    assert "screening_not_run" in codes(two.flags)
    assert all(not f.code.endswith("_screen") for r in two.offers for f in r.flags)
    assert all(r.deviation_from_others_pct is not None for r in two.offers)
    three_offers = table(three("10000.000", "100000.000", "100000.000"))
    assert "screening_not_run" not in codes(three_offers.flags)
    assert "abnormally_low_screen" in codes(three_offers.offers[0].flags)


def test_no_offers():
    t = table([])
    assert codes(t.flags) == ["no_offers"]
    assert t.statistics is None and t.offers == []


def test_single_offer():
    t = table([bid(1, "Soumissionnaire A", "100000.000")])
    assert codes(t.flags) == ["single_offer"]
    assert t.offers[0].deviation_from_others_pct is None
    assert t.statistics.count == 1 and t.statistics.spread_pct == Decimal("0.0")


def test_even_median_is_exact():
    entries = [bid(i, f"Soumissionnaire {c}", a) for i, (c, a) in
               enumerate(zip("ABCD", ["100.000", "200.000", "300.001", "400.000"]), 1)]
    t = table(entries)
    assert t.statistics.median == Decimal("250.0005")
    assert t.statistics.minimum == Decimal("100.000") and t.statistics.maximum == Decimal("400.000")


def test_deviation_rounding_half_up():
    # median of the others (200 and 200) is 200; 200.5 is +0.25 % -> 0.3 half-up
    t = table(three("200.500", "200.000", "200.000"))
    assert t.offers[0].deviation_from_others_pct == Decimal("0.3")
    t = table(three("199.500", "200.000", "200.000"))
    assert t.offers[0].deviation_from_others_pct == Decimal("-0.3")


def test_spread_pct_is_percent():
    t = table(three("90000.000", "100000.000", "110000.000"))
    assert t.statistics.spread_pct == Decimal("20.0")


def test_identical_amount_two_bidders():
    t = table(three("100000.000", "100000.000", "150000.000"))
    assert "identical_amount" in codes(t.offers[0].flags)
    assert "identical_amount" in codes(t.offers[1].flags)
    assert "identical_amount" not in codes(t.offers[2].flags)


def test_duplicate_bidder_normalized():
    entries = [bid(1, "Soumissionnaire A", "100000.000"), bid(2, "  soumissionnaire   a ", "100000.000"),
               bid(3, "Soumissionnaire C", "110000.000")]
    t = table(entries)
    for row in t.offers[:2]:
        assert "duplicate_bidder" in codes(row.flags)
        assert "identical_amount" not in codes(row.flags)
    assert t.offers[2].flags == []


def test_bid_after_opening_uses_current_opening():
    stale = bid(1, "Soumissionnaire A", "1000.000", on=date(2026, 3, 5), flags=["bid_after_opening"])
    assert "bid_after_opening" not in codes(table([stale]).offers[0].flags)   # opening is 10 March
    late_opening = lot(opening=date(2026, 3, 1))
    unflagged = bid(1, "Soumissionnaire A", "1000.000", on=date(2026, 3, 5))
    assert "bid_after_opening" in codes(table([unflagged], the_lot=late_opening).offers[0].flags)
    on_day = bid(1, "Soumissionnaire A", "1000.000", on=OPENING)
    assert "bid_after_opening" not in codes(table([on_day]).offers[0].flags)
    assert "bid_after_opening" not in codes(table([unflagged], the_lot=lot(opening=None)).offers[0].flags)


def test_corrected_offer_uses_the_correction():
    old = bid(1, "Soumissionnaire A", "50000.000", superseded_by=4)
    new = bid(4, "Soumissionnaire A", "100000.000", corrects=1)
    t = table([old, bid(2, "Soumissionnaire B", "110000.000"), new])
    assert [r.amount_excl_vat for r in t.offers] == [Decimal("110000.000"), Decimal("100000.000")]
    assert len(t.offers) == 2 and Decimal("50000.000") not in {r.amount_excl_vat for r in t.offers}


def test_sessions_listed_in_date_order():
    t = table([session(2, date(2026, 3, 20)), session(1, date(2026, 3, 15), body="opening"),
               session(3, date(2026, 3, 20))])
    assert [s.entry_id for s in t.sessions] == [1, 2, 3]
    assert t.sessions[0].body == "opening"


def test_simulated_entry_labels_table():
    t = table([bid(1, "Soumissionnaire A", "1000.000", label="simulé")])
    assert t.simulated and t.label == "simulé" and "simulated_entries" in codes(t.flags)
    plain = table([bid(1, "Soumissionnaire A", "1000.000")])
    assert not plain.simulated and plain.label == "recorded"
    assert table([session(1, date(2026, 3, 20), label="simulé")]).simulated


def test_flag_citations():
    entries = three("50000.000", "100000.000", "100000.000")
    flag = table(entries).offers[0].flags[0]
    assert flag.code == "abnormally_low_screen" and flag.article is None and "to_confirm" in flag.flags
    cited = table(entries, scr=screening("active", "Art. 99", "v1")).offers[0].flags[0]
    assert cited.article == "Art. 99" and cited.version == "v1" and cited.status == "active"
    half = table(entries, scr=screening("active", "Art. 99", None)).offers[0].flags[0]
    assert half.article is None and half.version is None
    target = RuleResult(rule_id="evaluation_target", value=date(2026, 3, 25), unit="date", formula="f",
                        source="s", kind="internal", status="inactive", flags=["inactive"],
                        details={"over_target": True})
    over = [f for f in table(entries, target=target).flags if f.code == "evaluation_over_target"][0]
    assert (over.kind, over.status, over.rule_id) == ("internal", "inactive", "evaluation_target")
    assert over.article is None and over.version is None and over.flags == ["inactive"]
    under = target.model_copy(update={"details": {"over_target": False}})
    assert "evaluation_over_target" not in codes(table(entries, target=under).flags)


def test_days_to_j120_signed():
    assert table([], as_of=date(2026, 7, 1)).days_to_j120 == 8
    assert table([], as_of=date(2026, 7, 9)).days_to_j120 == 0
    assert table([], as_of=date(2026, 7, 12)).days_to_j120 == -3
    assert table([], the_lot=lot(j120=None)).days_to_j120 is None


def _walk(value):
    assert not isinstance(value, float)
    if isinstance(value, dict):
        for v in value.values():
            _walk(v)
    elif isinstance(value, list):
        for v in value:
            _walk(v)


def test_no_float_in_output():
    t = table(three("90000.000", "100000.000", "110000.000") + [session(9, date(2026, 3, 20))])
    _walk(t.model_dump())
    assert "awardee" not in t.model_dump_json() and "Attributaire" not in t.model_dump_json()


def test_superseded_session_excluded():
    old = session(1, date(2026, 3, 15)).model_copy(update={"superseded_by": 4})
    new = session(4, date(2026, 3, 18))
    t = table([old, session(2, date(2026, 3, 16), body="opening"), new])
    assert [s.entry_id for s in t.sessions] == [2, 4]
    assert [s.held_on for s in t.sessions] == [date(2026, 3, 16), date(2026, 3, 18)]
