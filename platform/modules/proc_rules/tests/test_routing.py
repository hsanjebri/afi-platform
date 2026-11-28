"""Committee routing: a committee is named only from confirmed catalogue rules and one matching route. Committees,
thresholds and rules here are invented; the shipped catalogue holds none, so it routes nothing."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_rules import citations
from modules.proc_rules.contract import CommitteeCase, route_committee
from modules.proc_rules.tests.helpers import invented_corpus, real_catalogue, record

BOTH = {"lower": True, "upper": True}


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()
    yield
    citations.clear_cache()


def _route(committee: str, lo=None, hi=None, categories=None, bounds=BOTH) -> dict:
    return {"committee": committee, "categories": categories, "min_ttc": lo, "max_ttc": hi,
            "bounds_inclusive": dict(bounds)}


def _rule(rule_id: str, routes: list[dict], stage: str = "opening", article: str = "11") -> dict:
    return {"id": rule_id, "kind": "legal", "source": "Règle inventée pour un test",
            "citation": {"text": "decree", "article": article}, "status": "active", "stage": stage, "routes": routes}


def _catalogue(rules: list[dict], confirmed: tuple[str, ...] = ("all",), version: str = "v3"):
    """The shipped catalogue with the given routing rules; the named rules (or all) confirmed on an invented text."""
    cat = real_catalogue()
    cat.data["committee_routing"] = rules
    text_id, version = invented_corpus(sorted({r["citation"]["article"] for r in rules}), version=version, cat=cat)
    for r in rules:
        if confirmed == ("all",) or r["id"] in confirmed:
            record(r["id"], cat, text_id, version, by="Personne Inventee")
    return cat


def _case(ttc="100", stage="opening", category=None) -> CommitteeCase:
    return CommitteeCase(stage=stage, category=category, estimated_ttc=Decimal(ttc))


def test_shipped_catalogue_routes_every_case_to_undetermined():
    cat = real_catalogue()
    assert cat.committee_routing == []
    for stage in ("opening", "evaluation", "award"):
        for category in (None, "works", "supplies"):
            for ttc in ("0", "1", "50000", "10000000"):
                r = route_committee(_case(ttc, stage, category), cat)
                assert r.value is None and r.status == "to_confirm" and r.kind == "legal"
                assert r.details["outcome"] == "undetermined" and r.details["reason"] == "no_routing_rule_for_stage"
                assert r.details["version"] is None and r.details["article"] is None
    assert route_committee(_case()).details["outcome"] == "undetermined"  # default catalogue too


def test_routing_is_undetermined_no_rule_for_stage():
    cat = _catalogue([_rule("routing_a", [_route("committee_a")], stage="award")])
    r = route_committee(_case(stage="opening"), cat)
    assert r.value is None and r.status == "to_confirm"
    assert r.details["reason"] == "no_routing_rule_for_stage" and r.details["rules"] == []
    assert route_committee(_case(stage="award"), cat).details["outcome"] == "routed"  # the premise


def test_routing_is_undetermined_rule_not_confirmed():
    cat = _catalogue([_rule("routing_a", [_route("committee_a")])], confirmed=())
    r = route_committee(_case(), cat)
    assert r.value is None and r.status == "to_confirm" and "to_confirm" in r.flags
    assert r.details["outcome"] == "undetermined" and r.details["reason"] == "routing_rule_not_confirmed"
    assert r.details["rules"] == ["routing_a"] and r.details["candidates"] == []
    assert r.details["version"] is None and r.details["article"] is None


def test_routing_is_undetermined_no_matching_route():
    cat = _catalogue([_rule("routing_a", [_route("committee_a", 0, 100), _route("committee_b", 200, 300),
                                          _route("committee_c", 0, 1000, categories=["works"])])])
    r = route_committee(_case("150", category="supplies"), cat)
    assert r.value is None and r.status == "to_confirm"
    assert r.details["outcome"] == "undetermined" and r.details["reason"] == "no_matching_route"
    assert r.details["candidates"] == [] and r.details["version"] is None
    assert route_committee(_case("150", category=None), cat).details["reason"] == "no_matching_route"


def test_routing_is_undetermined_ambiguous_routes():
    cat = _catalogue([_rule("routing_a", [_route("committee_a", 0, 200), _route("committee_b", 100, 300)])])
    r = route_committee(_case("150"), cat)
    assert r.value is None and r.status == "to_confirm"
    assert r.details["outcome"] == "undetermined" and r.details["reason"] == "ambiguous_routes"
    assert r.details["candidates"] == ["committee_a", "committee_b"] and r.details["version"] is None
    assert route_committee(_case("50"), cat).value == "committee_a"  # outside the overlap it routes


def test_routing_is_undetermined_when_one_rule_of_the_stage_is_unconfirmed():
    rules = [_rule("routing_a", [_route("committee_a", 0, 100)]),
             _rule("routing_b", [_route("committee_b", 101, None)], article="12")]
    cat = _catalogue(rules, confirmed=("routing_a",))
    # the value matches only the confirmed rule's route, and still nothing is named
    r = route_committee(_case("50"), cat)
    assert r.value is None and r.status == "to_confirm"
    assert r.details["reason"] == "routing_rule_not_confirmed" and r.details["rules"] == ["routing_a", "routing_b"]
    full = _catalogue(rules)
    assert route_committee(_case("50"), full).value == "committee_a"  # both confirmed: it routes


def test_routing_routes_only_on_confirmed_unique_match():
    cat = _catalogue([_rule("routing_a", [_route("committee_a", 0, 99), _route("committee_b", 101, None)])])
    r = route_committee(_case("50"), cat)
    assert r.value == "committee_a" and r.status == "active" and r.flags == []
    assert r.details["outcome"] == "routed" and r.details["reason"] is None
    assert r.details["candidates"] == ["committee_a"] and r.rule_id == "committee_routing" and r.unit == "committee"
    assert route_committee(_case("500"), cat).value == "committee_b"
    # the same catalogue, nothing confirmed: the same case names nobody
    unconfirmed = _catalogue([_rule("routing_a", [_route("committee_a", 0, 99)])], confirmed=())
    assert route_committee(_case("50"), unconfirmed).value is None


def test_routing_filters_on_category():
    cat = _catalogue([_rule("routing_a", [_route("committee_a", categories=["works"]),
                                          _route("committee_b", categories=["supplies", "services"])])])
    assert route_committee(_case(category="works"), cat).value == "committee_a"
    assert route_committee(_case(category="services"), cat).value == "committee_b"
    assert route_committee(_case(category=None), cat).details["reason"] == "no_matching_route"


@pytest.mark.parametrize("lower,upper", [(True, True), (True, False), (False, True), (False, False)])
def test_routing_bounds_follow_inclusiveness(lower, upper):
    cat = _catalogue([_rule("routing_a", [_route("committee_a", 100, 200, bounds={"lower": lower, "upper": upper})])])
    assert (route_committee(_case("100"), cat).value == "committee_a") is lower
    assert (route_committee(_case("200"), cat).value == "committee_a") is upper
    for inside in ("100.01", "150", "199.99"):
        assert route_committee(_case(inside), cat).value == "committee_a"
    for outside in ("99.99", "200.01", "0"):
        assert route_committee(_case(outside), cat).details["reason"] == "no_matching_route"


def test_routing_bound_values_given_as_float_and_decimal_are_the_same_bound():
    cat = _catalogue([_rule("routing_a", [_route("committee_a", 100.0, 200, bounds={"lower": True, "upper": False})])])
    assert route_committee(_case("100.000"), cat).value == "committee_a"
    assert route_committee(_case("200.000"), cat).details["reason"] == "no_matching_route"


def test_routed_result_cites_article_and_version():
    cat = _catalogue([_rule("routing_a", [_route("committee_a", 0, 99)], article="11")], version="v3")
    r = route_committee(_case("50"), cat)
    assert r.status == "active" and r.details["article"] == "11" and r.details["version"] == "v3"
    other = _catalogue([_rule("routing_a", [_route("committee_a", 0, 99)], article="11")], version="v9")
    assert route_committee(_case("50"), other).details["version"] == "v9"  # the version read, not a constant


def test_undetermined_result_carries_no_article_or_version():
    for cat, case in ((_catalogue([_rule("routing_a", [_route("committee_a", 0, 9)])], confirmed=()), _case("5")),
                      (_catalogue([_rule("routing_a", [_route("committee_a", 0, 9)])]), _case("50")),
                      (real_catalogue(), _case("5"))):
        r = route_committee(case, cat)
        assert r.status == "to_confirm" and r.details["article"] is None and r.details["version"] is None


def test_routing_falls_back_to_undetermined_when_the_rule_is_edited_after_confirmation():
    cat = _catalogue([_rule("routing_a", [_route("committee_a", 0, 99)])])
    assert route_committee(_case("50"), cat).value == "committee_a"
    cat.data["committee_routing"][0]["routes"][0]["committee"] = "committee_z"  # a value changed: confirmation voided
    r = route_committee(_case("50"), cat)
    assert r.value is None and r.details["reason"] == "routing_rule_not_confirmed"


def test_routing_pending_bounds_inclusiveness_is_not_confirmed():
    route = _route("committee_a", 0, 99)
    del route["bounds_inclusive"]
    cat = _catalogue([_rule("routing_a", [route])])
    r = route_committee(_case("50"), cat)
    assert r.value is None and r.details["reason"] == "routing_rule_not_confirmed"


def test_case_validation():
    with pytest.raises(ValidationError):
        CommitteeCase(stage="Opening", category=None, estimated_ttc=Decimal("1"))
    with pytest.raises(ValidationError):
        CommitteeCase(stage="opening", category=None, estimated_ttc=Decimal("-1"))
    with pytest.raises(ValidationError):
        CommitteeCase(stage="opening", category=None, estimated_ttc=Decimal("NaN"))
