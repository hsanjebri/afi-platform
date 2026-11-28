import copy
import os
import re

import pytest
import yaml

from kernel.config import get_settings
from modules.proc_rules.adapters.yaml_catalogue import (
    Catalogue, catalogue_problems, citation, fingerprint, get_catalogue, pending_fields,
)

EXPECTED_ARTICLES = ["51", "51", "53", "58", "60", "72", "101", "101", "102", "103", "103", "104", "104"]


def shipped() -> Catalogue:
    return Catalogue.load(get_settings().rules_path)


def legal_deadlines(cat: Catalogue) -> list[dict]:
    return [d for d in cat.data["deadlines"] if d["kind"] == "legal"]


def mini(**overrides) -> Catalogue:
    """Small in-memory catalogue; overrides replace keys of the offer-validity rule."""
    rule = {"id": "r1", "kind": "legal", "source": "x", "days": 5, "status": "to_confirm",
            "citation": {"text": "decree", "article": "1"}, "reading": "period"}
    rule.update(overrides)
    return Catalogue({"deadlines": [rule]})


def test_every_legal_rule_has_a_citation():
    cat = shipped()
    rules = cat.legal_rules()
    assert "article_50_thresholds" in rules
    for rule_id, entry in rules.items():
        text, _ = citation(entry)
        assert text in cat.data["source_texts"], rule_id
        assert isinstance(entry.get("citation"), dict) and "article" in entry["citation"], rule_id
    assert [citation(d)[1] for d in legal_deadlines(cat) if d["id"] != "offer_validity_legal_120"] == EXPECTED_ARTICLES
    assert citation(cat.deadline("offer_validity_legal_120")) == ("decree", None)


def test_no_legal_rule_is_active_in_yaml():
    for rule_id, entry in shipped().legal_rules().items():
        assert entry["status"] != "active", rule_id


def test_shipped_catalogue_has_no_problem():
    assert catalogue_problems(shipped()) == []


def test_citation_article_matches_source_string():
    cat = shipped()
    for d in legal_deadlines(cat):
        m = re.match(r"Art\. (\d+)", d["source"])
        if d["id"] == "offer_validity_legal_120":
            assert m is None
            continue
        assert m and citation(d)[1] == m.group(1), d["id"]
    th = cat.thresholds
    assert citation(th)[1] == re.match(r"Art\. (\d+)", th["source"]).group(1)


def test_fingerprint_ignores_status_only():
    entry = copy.deepcopy(shipped().deadline("control_commission_opinion"))
    base = fingerprint(entry)
    assert len(base) == 64
    assert fingerprint({**entry, "status": "active"}) == base
    for key, value in (("days", 21), ("citation", {"text": "decree", "article": "73"}), ("trigger", "other")):
        assert fingerprint({**entry, key: value}) != base, key
    assert fingerprint({k: v for k, v in entry.items() if k != "status"}) == base


def test_pending_fields_of_shipped_rules():
    cat = shipped()
    assert pending_fields(cat.deadline("offer_validity_legal_120")) == ["reading"]
    assert pending_fields(cat.thresholds) == ["bounds_inclusive", "procedure_above_max", "procedure_below_min"]
    assert pending_fields(cat.deadline("payment_order")) == []


@pytest.mark.parametrize("value", [None, "periode"])
def test_reading_null_is_a_problem(value):
    cat = mini(reading=value)
    assert pending_fields(cat.rule("r1")) == ["reading"]
    assert catalogue_problems(cat) == [f"r1: reading = {value!r} is not valid"]


def test_reading_misspelt_is_a_problem():
    for value in ("periode", "Period", "ceilling", "", 120, True):
        cat = mini(reading=value)
        assert pending_fields(cat.rule("r1")) == ["reading"], value
        assert catalogue_problems(cat) == [f"r1: reading = {value!r} is not valid"], value
    placeholder = mini(reading="to_confirm")
    assert pending_fields(placeholder.rule("r1")) == ["reading"]
    assert catalogue_problems(placeholder) == []


def test_valid_reading_and_bounds_are_not_pending():
    for reading in ("period", "ceiling"):
        assert pending_fields(mini(reading=reading).rule("r1")) == []
    th = copy.deepcopy(shipped().thresholds)
    th.update(bounds_inclusive={"lower": True, "upper": False},
              procedure_below_min="open_tender", procedure_above_max="tender_x2")
    assert pending_fields(th) == []
    th["bounds_inclusive"] = {"lower": True}
    assert pending_fields(th) == ["bounds_inclusive"]
    th["bounds_inclusive"] = {"lower": 1, "upper": 0}
    assert catalogue_problems(Catalogue({"simplified_procedure_thresholds": th})) == [
        f"article_50_thresholds: bounds_inclusive = {{'lower': 1, 'upper': 0}} is not valid"]
    th.update(bounds_inclusive={"lower": True, "upper": True}, procedure_below_min="Open Tender")
    assert pending_fields(th) == ["procedure_below_min"]


def test_route_bounds_are_checked_per_route():
    route = {"id": "c1", "kind": "legal", "stage": "s", "status": "to_confirm",
             "citation": {"text": "decree", "article": "9"},
             "routes": [{"committee": "a", "min_ttc": 1, "max_ttc": 2, "bounds_inclusive": {"lower": True, "upper": True}},
                        {"committee": "b", "min_ttc": 2, "max_ttc": 3, "bounds_inclusive": "to_confirm"},
                        {"committee": "c", "min_ttc": 3, "max_ttc": 4, "bounds_inclusive": None}]}
    cat = Catalogue({"committee_routing": [route]})
    assert pending_fields(route) == ["routes.1.bounds_inclusive", "routes.2.bounds_inclusive"]
    assert catalogue_problems(cat) == ["c1: routes.2.bounds_inclusive = None is not valid"]


def test_inverted_bounds_are_a_problem():
    th = {"id": "article_50_thresholds", "kind": "legal", "categories": {"works": {"min": 5, "max": 5}}}
    assert any("categories.works" in p for p in catalogue_problems(Catalogue({"simplified_procedure_thresholds": th})))


def test_duplicate_rule_id_is_refused():
    cat = Catalogue({"deadlines": [{"id": "a", "kind": "legal"}, {"id": "a", "kind": "legal"}]})
    with pytest.raises(ValueError):
        cat.legal_rules()
    assert catalogue_problems(cat) and "duplicate" in catalogue_problems(cat)[0]
    clash = Catalogue({"deadlines": [{"id": "article_50_thresholds", "kind": "legal"}],
                       "simplified_procedure_thresholds": {"categories": {}}})
    with pytest.raises(ValueError):
        clash.legal_rules()


def test_rule_lookup():
    cat = shipped()
    assert cat.rule("payment_order")["days"] == 30
    assert cat.rule("article_50_thresholds") is cat.thresholds
    assert cat.rule("late_penalty") is cat.penalty
    assert cat.rule("offer_validity_j120")["kind"] == "contractual"
    with pytest.raises(KeyError):
        cat.rule("nope")
    assert "offer_validity_j120" not in cat.legal_rules()


def test_catalogue_reloads_when_the_file_changes(tmp_path, monkeypatch):
    path = tmp_path / "rules.yaml"
    data = yaml.safe_load(get_settings().rules_path.read_text(encoding="utf-8"))
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(path))
    get_settings.cache_clear()
    try:
        assert get_catalogue().deadline("payment_order")["days"] == 30
        assert get_catalogue() is get_catalogue()
        data["deadlines"] = [dict(d, days=31) if d["id"] == "payment_order" else d for d in data["deadlines"]]
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
        os.utime(path, ns=(1, 1))
        assert get_catalogue().deadline("payment_order")["days"] == 31
        other = tmp_path / "other.yaml"
        data["deadlines"] = [dict(d, days=32) if d["id"] == "payment_order" else d for d in data["deadlines"]]
        other.write_text(yaml.safe_dump(data), encoding="utf-8")
        monkeypatch.setenv("RASSED_RULES_FILE", str(other))
        get_settings.cache_clear()
        assert get_catalogue().deadline("payment_order")["days"] == 32
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_committee_routing_ships_empty():
    cat = shipped()
    assert cat.data["committee_routing"] == []
    assert cat.committee_routing == []
    assert Catalogue({}).committee_routing == []


def test_shipped_catalogue_maps_the_decree_text_to_confirm():
    cat = shipped()
    assert cat.data["citation_texts"] == {"decree": "to_confirm"}
    assert cat.corpus_text_id("decree") is None  # nobody has loaded the consolidated decree


@pytest.mark.parametrize("value", ["reel-decret-v1", "a", "0-x", "to_confirm"])
def test_valid_citation_texts_values_are_no_problem(value):
    cat = Catalogue({"citation_texts": {"decree": value}})
    assert catalogue_problems(cat) == []
    assert cat.corpus_text_id("decree") == (None if value == "to_confirm" else value)


@pytest.mark.parametrize("value", [None, "", "Decret", "decret v1", "-decret", "décret", 3, True, ["a"], "x" * 65])
def test_invalid_citation_texts_value_is_a_problem_and_unbound(value):
    cat = Catalogue({"citation_texts": {"decree": value}})
    assert catalogue_problems(cat) == [f"citation_texts.decree = {value!r} is not a valid corpus text id"]
    assert cat.corpus_text_id("decree") is None


def test_citation_texts_that_is_not_a_mapping_is_a_problem():
    cat = Catalogue({"citation_texts": "decree"})
    assert catalogue_problems(cat) == ["citation_texts = 'decree' is not a mapping"]
    assert cat.corpus_text_id("decree") is None
    assert Catalogue({}).corpus_text_id("decree") is None and catalogue_problems(Catalogue({})) == []


@pytest.mark.parametrize("spelled", ["Legal", "legal ", " LEGAL", "legale", "", "recommendation", None, 3])
def test_a_misspelt_kind_is_a_problem_and_the_entry_is_read_as_legal(spelled):
    cat = mini(kind=spelled)
    assert catalogue_problems(cat) == [f"r1: kind = {spelled!r} is not one of legal, contractual, internal"]
    assert "r1" in cat.legal_rules()  # it carries a citation: fail closed


def test_a_deadline_without_kind_is_a_problem():
    rule = {"id": "r1", "source": "x", "days": 5, "status": "active", "citation": {"text": "decree", "article": "1"}}
    cat = Catalogue({"deadlines": [rule]})
    assert catalogue_problems(cat) == ["r1: kind = None is not one of legal, contractual, internal"]
    assert "r1" in cat.legal_rules()
    plain = Catalogue({"deadlines": [{"id": "r2", "source": "x", "days": 5, "status": "active"}]})
    assert catalogue_problems(plain) == ["r2: kind = None is not one of legal, contractual, internal"]
    assert plain.legal_rules() == {}


@pytest.mark.parametrize("kind", ["legal", "contractual", "internal"])
def test_exact_kinds_are_no_problem(kind):
    assert catalogue_problems(mini(kind=kind)) == []
