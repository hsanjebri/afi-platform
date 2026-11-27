from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from modules.proc_rules.adapters.yaml_catalogue import Catalogue
from modules.proc_rules.contract import (
    article_50_check, days_left, evaluation_target, j120_milestones, late_penalty,
    legal_offer_validity, parse_rate,
)

AS_OF = date(2026, 11, 27)


# --- J120 milestones -------------------------------------------------------
def test_milestones_offsets_from_opening():
    r = j120_milestones(datetime(2026, 8, 4, 9, 30))  # tender 10
    assert r.value == {"j60": date(2026, 10, 4), "j120_minus_45": date(2026, 10, 19),
                       "j90": date(2026, 11, 3), "j120": date(2026, 12, 3)}
    assert r.kind == "contractual" and r.status == "active"
    assert "validity_to_confirm_per_tender" in r.flags
    assert "121" in r.formula and r.source.startswith("Tracking sheet")


@pytest.mark.afi_data
def test_milestones_match_afi_sheet_for_all_lots():
    from modules.proc_contracts.contract import list_tenders
    for t in list_tenders():
        if t.opening:
            assert j120_milestones(t.opening).value["j120"] == t.j120.date()


def test_milestones_cross_year_and_leap():
    assert j120_milestones(date(2027, 11, 1)).value["j120"] == date(2028, 3, 1)  # 2028 leap year
    assert j120_milestones(date(2026, 12, 31)).value["j60"] == date(2027, 3, 2)


# --- legal 120 days, citation gate, formula from the catalogue --------------
def _cat(j120_days=121, legal_days=120, status="to_confirm", article=None, version=None):
    return Catalogue({"deadlines": [
        {"id": "offer_validity_j120", "kind": "contractual", "source": "synthetic",
         "days": j120_days, "milestones": {"j60": 61, "j90": 91, "j120_minus_45": 76},
         "status": "active"},
        {"id": "offer_validity_legal_120", "kind": "legal", "source": "synthetic",
         "article": article, "version": version, "days": legal_days, "status": status},
    ]})


def test_legal_offer_validity_is_opening_plus_120():
    r = legal_offer_validity(date(2026, 8, 4))
    assert r.value == date(2026, 12, 2) and r.unit == "date"
    assert r.kind == "legal" and r.status == "to_confirm"
    assert "citation_missing" in r.flags
    assert r.details["citable"] is False
    assert "120" in r.formula


@pytest.mark.parametrize("opening,legal,j120", [
    (date(2026, 8, 4), date(2026, 12, 2), date(2026, 12, 3)),
    (date(2026, 12, 31), date(2027, 4, 30), date(2027, 5, 1)),
    (date(2027, 2, 28), date(2027, 6, 28), date(2027, 6, 29)),
    (datetime(2026, 8, 4, 23, 59), date(2026, 12, 2), date(2026, 12, 3)),
])
def test_legal_is_one_day_before_j120(opening, legal, j120):
    assert legal_offer_validity(opening).value == legal
    assert j120_milestones(opening).value["j120"] == j120


def test_legal_and_j120_around_leap_day():
    assert legal_offer_validity(date(2027, 11, 1)).value == date(2028, 2, 29)
    assert j120_milestones(date(2027, 11, 1)).value["j120"] == date(2028, 3, 1)
    assert legal_offer_validity(date(2026, 11, 1)).value == date(2027, 3, 1)
    assert j120_milestones(date(2026, 11, 1)).value["j120"] == date(2027, 3, 2)


def test_opening_time_of_day_is_ignored():
    early, late = datetime(2026, 8, 4, 0, 0), datetime(2026, 8, 4, 23, 59)
    assert legal_offer_validity(early).value == legal_offer_validity(late).value == date(2026, 12, 2)
    assert j120_milestones(early).value == j120_milestones(late).value
    assert j120_milestones(late).value["j120"] == date(2026, 12, 3)


@pytest.mark.parametrize("status,article,version,citable,missing", [
    ("to_confirm", "A1", "V1", False, False),
    ("active", None, "V1", False, True),
    ("active", "A1", None, False, True),
    ("active", "   ", "V1", False, True),
    ("active", "A1", "", False, True),
    ("active", " A1 ", " V1 ", True, False),
])
def test_citable_only_when_active_with_article_and_version(status, article, version, citable, missing):
    r = legal_offer_validity(date(2026, 8, 4), _cat(status=status, article=article, version=version))
    assert r.details["citable"] is citable
    assert ("citation_missing" in r.flags) is missing
    if missing:
        blank = lambda x: x is None or not str(x).strip()  # noqa: E731
        assert (r.details["article"] is None) == blank(article)
        assert (r.details["version"] is None) == blank(version)
    if citable:
        assert r.details["article"] == "A1" and r.details["version"] == "V1"


def test_j120_formula_text_is_exact():
    assert j120_milestones(date(2026, 8, 4)).formula == (
        "opening + {j60: 61, j120_minus_45: 76, j90: 91, j120: 121} days (calendar)")


def test_formula_follows_catalogue():
    cat = _cat(j120_days=122, legal_days=119)
    j = j120_milestones(date(2026, 8, 4), cat)
    assert "j120: 122" in j.formula and j.value["j120"] == date(2026, 12, 4)
    lg = legal_offer_validity(date(2026, 8, 4), cat)
    assert "119" in lg.formula and lg.value == date(2026, 12, 1)


# --- days left -------------------------------------------------------------
@pytest.mark.parametrize("deadline,expected", [
    (date(2026, 11, 27), 0), (date(2026, 11, 28), 1), (date(2026, 11, 26), -1),
    (datetime(2026, 12, 3, 9, 30), 6),  # tender 10 (DATA_NOTES: 6 days left)
    (datetime(2026, 9, 17, 9, 30), -71),
])
def test_days_left_boundaries(deadline, expected):
    r = days_left(deadline, AS_OF)
    assert r.value == expected and r.unit == "days"


# --- late penalty ----------------------------------------------------------
def test_penalty_zero_days():
    r = late_penalty(100_000, "1/600", 0)
    assert r.value == Decimal("0.000") and r.details["capped"] is False


def test_penalty_just_under_cap():
    r = late_penalty(100_000, "1/600", 29)
    assert r.value == Decimal("4833.333") and r.details["capped"] is False


@pytest.mark.parametrize("rate,days", [("1/600", 30), ("1/1000", 50), ("1/400", 20)])
def test_penalty_exactly_at_cap(rate, days):
    r = late_penalty(100_000, rate, days)
    assert r.value == Decimal("5000.000")
    assert r.details["uncapped"] == r.details["cap"] == Decimal("5000.000")
    assert r.details["capped"] is False


def test_penalty_just_over_cap():
    r = late_penalty(100_000, "1/600", 31)
    assert r.details["uncapped"] == Decimal("5166.667")
    assert r.value == Decimal("5000.000") and r.details["capped"] is True


def test_penalty_far_over_cap():
    assert late_penalty(100_000, "1/400", 365).value == Decimal("5000.000")


def test_penalty_cap_uses_final_amount():
    r = late_penalty(100_000, "1/1000", 45, final_amount_excl_vat=80_000)
    assert r.details["cap"] == Decimal("4000.000")
    assert r.value == Decimal("4000.000") and r.details["capped"] is True
    assert "final_amount_assumed_equal_to_amount" not in r.flags


def test_penalty_rounding_to_millime_and_flags():
    r = late_penalty(12_345.67, "1/1000", 7)
    assert r.value == Decimal("86.420")  # 86.41969
    assert "human_validation_required" in r.flags
    assert "final_amount_assumed_equal_to_amount" in r.flags
    assert r.status == "active" and r.kind == "contractual"
    assert "5%" in r.formula


@pytest.mark.parametrize("kwargs", [
    {"amount_excl_vat": -1, "daily_rate": "1/600", "days_late": 1},
    {"amount_excl_vat": 1000, "daily_rate": "1/600", "days_late": -1},
    {"amount_excl_vat": 1000, "daily_rate": "1/600", "days_late": 1.5},
    {"amount_excl_vat": 1000, "daily_rate": "0", "days_late": 1},
    {"amount_excl_vat": 1000, "daily_rate": "2", "days_late": 1},
    {"amount_excl_vat": 1000, "daily_rate": "1/600", "days_late": 1, "final_amount_excl_vat": -5},
])
def test_penalty_rejects_invalid_inputs(kwargs):
    with pytest.raises(ValueError):
        late_penalty(**kwargs)


def test_parse_rate_forms():
    assert parse_rate("1/600") == Fraction(1, 600)
    assert parse_rate(0.001) == Fraction(1, 1000)
    assert parse_rate(Fraction(1, 400)) == Fraction(1, 400)


# --- article 50 ------------------------------------------------------------
CATS = {"works": (200_000, 500_000), "it_telecom_studies_and_supplies": (100_000, 200_000),
        "other_supplies_and_services": (100_000, 300_000), "other_studies": (50_000, 100_000)}


@pytest.mark.parametrize("category", CATS)
def test_article_50_boundaries(category):
    lo, hi = CATS[category]
    assert article_50_check(category, lo - 1).value == "below_min"
    assert article_50_check(category, lo).value == "simplified_range"
    assert article_50_check(category, (lo + hi) / 2).value == "simplified_range"
    assert article_50_check(category, hi).value == "simplified_range"
    assert article_50_check(category, hi + 1).value == "above_max"


def test_article_50_flags():
    mid = article_50_check("works", 300_000)
    assert mid.status == "to_confirm" and mid.flags == ["to_confirm"] and mid.kind == "legal"
    assert "Art. 50" in mid.source
    lo = article_50_check("works", 200_000)
    assert "at_boundary_inclusivity_to_confirm" in lo.flags
    assert lo.details["zone_if_exclusive"] == "below_min"
    assert article_50_check("works", 500_000).details["zone_if_exclusive"] == "above_max"


def test_article_50_rejects_unknown_category_and_negative():
    with pytest.raises(ValueError):
        article_50_check("bridge", 1)
    with pytest.raises(ValueError):
        article_50_check("works", -1)


# --- inactive internal rule ------------------------------------------------
def test_evaluation_target_is_inactive_but_computed():
    r = evaluation_target(datetime(2026, 8, 19), AS_OF)  # tender 11
    assert r.status == "inactive" and r.flags == ["inactive"] and r.kind == "internal"
    assert r.value == date(2026, 9, 3)
    assert r.details == {"evaluation_days": 100, "over_target": True}


def test_evaluation_target_boundary_15_days():
    assert evaluation_target(date(2026, 1, 1), AS_OF, date(2026, 1, 16)).details["over_target"] is False
    assert evaluation_target(date(2026, 1, 1), AS_OF, date(2026, 1, 17)).details["over_target"] is True
