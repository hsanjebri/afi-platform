"""Article 50: zones and procedure selection. Bounds are read from the shipped catalogue, never retyped; the
inclusiveness (pending in the shipped file) is supplied by test catalogues confirmed against an invented text."""
import inspect
from decimal import Decimal

import pytest

from modules.proc_rules import citations
from modules.proc_rules.contract import article_50_check, select_procedure
from modules.proc_rules.tests.helpers import catalogue_with, invented_corpus, real_catalogue, record

RID = "article_50_thresholds"
CATEGORIES = sorted(real_catalogue().thresholds["categories"])
BOUNDS = [(c, side) for c in CATEGORIES for side in ("min", "max")]


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()
    yield
    citations.clear_cache()


def _bound(category: str, side: str) -> int:
    return real_catalogue().thresholds["categories"][category][side]


def _active(lower: bool, upper: bool, **changes):
    """A catalogue whose article 50 rule reads active: bounds supplied, procedures named, confirmed."""
    values = {"bounds_inclusive": {"lower": lower, "upper": upper}, "procedure_below_min": "below_proc",
              "procedure_above_max": "above_proc", **changes}
    cat = catalogue_with(RID, **values)
    text_id, version = invented_corpus(["50"], version="v7")
    record(RID, cat, text_id, version)
    return cat


# --- G3 ----------------------------------------------------------------------
@pytest.mark.parametrize("category,side", BOUNDS)
def test_value_on_bound_returns_no_procedure_while_inclusiveness_unconfirmed(category, side):
    bound = _bound(category, side)
    shipped = real_catalogue()
    assert shipped.thresholds["bounds_inclusive"] == "to_confirm"  # the premise: pending in the shipped file
    for cat in (shipped, catalogue_with(RID, bounds_inclusive={"lower": True, "upper": True},
                                        procedure_below_min="below_proc", procedure_above_max="above_proc")):
        # second catalogue: booleans present in the YAML but the rule is not confirmed
        for value in (bound, float(bound), Decimal(f"{bound}.000")):
            r = select_procedure(category, value, cat)
            assert r.value is None and r.status == "to_confirm"
            assert r.details["outcome"] == "to_confirm_by_person" and r.details["zone"] == "on_bound_to_confirm"
            assert r.details["reason"] and r.details["version"] is None
            z = article_50_check(category, value, cat)
            assert z.value == "on_bound_to_confirm" and "at_boundary_inclusivity_to_confirm" in z.flags
            assert z.details["zone_if_inclusive"] == "simplified_range"
            assert z.details["zone_if_exclusive"] == ("below_min" if side == "min" else "above_max")


@pytest.mark.parametrize("category,side", BOUNDS)
@pytest.mark.parametrize("lower,upper", [(True, True), (True, False), (False, True), (False, False)])
def test_bounds_follow_confirmed_inclusiveness(category, side, lower, upper):
    cat = _active(lower, upper)
    lo, hi = _bound(category, "min"), _bound(category, "max")
    inclusive = lower if side == "min" else upper
    edge = lo if side == "min" else hi
    outside = "below_min" if side == "min" else "above_max"
    just_out, just_in = (edge - 1, edge + 1) if side == "min" else (edge + 1, edge - 1)
    assert article_50_check(category, just_out, cat).value == outside
    assert article_50_check(category, edge, cat).value == ("simplified_range" if inclusive else outside)
    assert article_50_check(category, just_in, cat).value == "simplified_range"
    r = select_procedure(category, edge, cat)
    assert r.status == "active" and r.details["outcome"] == "procedure"
    assert r.value == ("simplified" if inclusive else {"below_min": "below_proc", "above_max": "above_proc"}[outside])
    assert "at_boundary_inclusivity_to_confirm" not in r.flags


@pytest.mark.parametrize("category", CATEGORIES)
def test_strictly_inside_returns_simplified_with_rule_status(category):
    lo, hi = _bound(category, "min"), _bound(category, "max")
    r = select_procedure(category, (lo + hi) // 2)
    assert r.value == real_catalogue().thresholds["procedure_in_range"]
    assert r.details["outcome"] == "procedure" and r.details["reason"] is None
    assert r.status == "to_confirm" and r.kind == "legal" and r.rule_id == RID and r.unit == "procedure"
    assert "to_confirm" in r.flags and "Art. 50" in r.source
    z = article_50_check(category, (lo + hi) // 2)
    assert z.value == "simplified_range" and z.status == "to_confirm" and z.flags == ["to_confirm"]


@pytest.mark.parametrize("category,side", BOUNDS)
def test_one_millime_inside_each_bound(category, side):
    bound = Decimal(_bound(category, "min" if side == "min" else "max"))
    milli = Decimal("0.001")
    inside = bound + milli if side == "min" else bound - milli
    outside = bound - milli if side == "min" else bound + milli
    for cat in (None, _active(False, False), _active(True, True)):
        assert article_50_check(category, inside, cat).value == "simplified_range"
        assert article_50_check(category, outside, cat).value == ("below_min" if side == "min" else "above_max")
    assert select_procedure(category, inside).details["outcome"] == "procedure"


@pytest.mark.parametrize("category", CATEGORIES)
def test_min_minus_one_and_max_plus_one(category):
    lo, hi = _bound(category, "min"), _bound(category, "max")
    assert article_50_check(category, lo - 1).value == "below_min"
    assert article_50_check(category, hi + 1).value == "above_max"


@pytest.mark.parametrize("category", CATEGORIES)
def test_outside_range_is_undetermined_until_catalogued(category):
    lo, hi = _bound(category, "min"), _bound(category, "max")
    for value, zone in ((lo - 1, "below_min"), (hi + 1, "above_max")):
        r = select_procedure(category, value)
        assert r.value is None and r.details["outcome"] == "undetermined"
        assert r.details["zone"] == zone and r.details["reason"] == f"procedure_{zone}_not_in_catalogue"
    # a catalogued procedure is returned; an invalid one stays undetermined
    cat = _active(True, True)
    assert select_procedure(category, lo - 1, cat).value == "below_proc"
    assert select_procedure(category, hi + 1, cat).value == "above_proc"
    bad = _active(True, True, procedure_below_min="Not Valid", procedure_above_max=None)
    for value in (lo - 1, hi + 1):
        assert select_procedure(category, value, bad).details["outcome"] == "undetermined"


def test_unknown_category_and_negative_value_are_refused():
    for fn in (article_50_check, select_procedure):
        with pytest.raises(ValueError):
            fn("bridge", 1)
        with pytest.raises(ValueError):
            fn("works", -1)
        with pytest.raises(ValueError):
            fn("works", float("nan"))


def test_no_title_argument():
    for fn in (article_50_check, select_procedure):
        assert list(inspect.signature(fn).parameters) == ["category", "estimated_ttc", "cat"]


# --- G10 ---------------------------------------------------------------------
def test_select_procedure_cites_article_and_version_when_active():
    cat = _active(True, True)
    r = select_procedure("works", _bound("works", "min") + 1, cat)
    assert r.status == "active" and r.details["article"] == "50" and r.details["version"] == "v7"
    z = article_50_check("works", _bound("works", "min") + 1, cat)
    assert z.details["article"] == "50" and z.details["version"] == "v7"


def test_select_procedure_carries_no_version_when_not_active():
    cat = real_catalogue()
    cat.rule(RID)["status"] = "active"  # the file saying active changes nothing
    cat.rule(RID)["bounds_inclusive"] = {"lower": True, "upper": True}
    from modules.proc_rules.adapters.yaml_catalogue import Catalogue
    cat = Catalogue(cat.data)
    r = select_procedure("works", _bound("works", "min") + 1, cat)
    assert r.status == "to_confirm" and "to_confirm" in r.flags
    assert r.details["article"] is None and r.details["version"] is None
