"""The integrity section of the catalogue: three recommendations, validated apart from the legal rules."""
import copy

import pytest

from modules.proc_rules import citations
from modules.proc_rules.adapters.yaml_catalogue import Catalogue, catalogue_problems, integrity_entry_problems
from modules.proc_rules.citations import citation_state
from modules.proc_rules.confirm import list_rule_states
from modules.proc_rules.tests.helpers import real_catalogue

IDS = ["integrity_split_purchase", "integrity_single_offer", "integrity_abnormally_low_offer"]


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()
    yield
    citations.clear_cache()


def with_entry(rule_id, **changes):
    """A copy of the shipped catalogue where one integrity entry is changed (a None value removes the key)."""
    cat = real_catalogue()
    entry = cat.integrity[rule_id]
    for k, v in changes.items():
        if v is None:
            entry.pop(k, None)
        else:
            entry[k] = v
    return cat


def test_shipped_catalogue_has_the_three_integrity_rules():
    cat = real_catalogue()
    assert sorted(cat.integrity) == sorted(IDS)
    for rule_id in IDS:
        entry = cat.rule(rule_id)
        assert entry["kind"] == "recommendation" and "citation" not in entry and entry["status"] == "to_confirm"
        assert rule_id not in cat.legal_rules()
    assert catalogue_problems(cat) == []


@pytest.mark.parametrize("rule_id", IDS)
def test_integrity_rule_reads_to_confirm(rule_id):
    state = citation_state(rule_id, real_catalogue())
    assert state.status == "to_confirm" and state.kind == "recommendation"


def test_rule_states_list_the_three_ids():
    ids = [s.rule_id for s in list_rule_states(real_catalogue())]
    assert all(i in ids for i in IDS)


@pytest.mark.parametrize("changes, expected", [
    ({"kind": "legal"}, "integrity_single_offer: kind = 'legal' is not one of internal, recommendation"),
    ({"citation": {"text": "decree", "article": "50"}}, "integrity_single_offer: an integrity rule carries no citation"),
    ({"max_offers": None}, "integrity_single_offer: max_offers = None is not valid"),
    ({"max_offers": 0}, "integrity_single_offer: max_offers = 0 is not valid"),
    ({"competitive_natures": []}, "integrity_single_offer: competitive_natures = [] is not valid"),
])
def test_invalid_single_offer_entry_is_reported(changes, expected):
    assert expected in catalogue_problems(with_entry("integrity_single_offer", **changes))


@pytest.mark.parametrize("value", [0, 1.5, -0.2, "0.8", None, True])
def test_ratio_out_of_range_is_reported(value):
    cat = with_entry("integrity_abnormally_low_offer", min_ratio_to_estimate=value)
    problems = catalogue_problems(cat)
    assert f"integrity_abnormally_low_offer: min_ratio_to_estimate = {value!r} is not valid" in problems or value is None
    assert problems


def test_ratio_of_one_is_valid_and_split_parameters_are_checked():
    assert catalogue_problems(with_entry("integrity_abnormally_low_offer", min_ratio_to_estimate=1)) == []
    assert catalogue_problems(with_entry("integrity_split_purchase", min_members=1))
    assert catalogue_problems(with_entry("integrity_split_purchase", same_nature_min_similarity=0))
    assert catalogue_problems(with_entry("integrity_split_purchase", category_by_purchase_kind=None))


def test_entry_problems_of_a_clean_entry_is_empty():
    assert integrity_entry_problems(real_catalogue().integrity["integrity_single_offer"]) == []


def test_malformed_section_is_reported_not_raised():
    assert catalogue_problems(Catalogue({"integrity": "x"})) == ["integrity = 'x' is not a list"]
    assert catalogue_problems(Catalogue({"integrity": [3]})) == ["integrity.0: not a mapping with an id"]


def test_duplicate_integrity_id_is_reported():
    cat = real_catalogue()
    cat.data["integrity"].append(copy.deepcopy(cat.integrity["integrity_single_offer"]))
    assert any("duplicate rule id" in p for p in catalogue_problems(cat))


def test_a_deadline_with_kind_recommendation_is_still_reported():
    rule = {"id": "r1", "kind": "recommendation", "source": "x", "days": 5, "status": "active",
            "citation": {"text": "decree", "article": "1"}}
    cat = Catalogue({"deadlines": [rule]})
    assert catalogue_problems(cat) == ["r1: kind = 'recommendation' is not one of legal, contractual, internal"]


@pytest.mark.parametrize("with_citation", [False, True])
def test_legal_spelled_integrity_entry_never_reads_active(with_citation):
    changes = {"kind": "legal", "status": "active"}
    if with_citation:
        changes["citation"] = {"text": "decree", "article": "50"}
    cat = with_entry("integrity_single_offer", **changes)
    assert "integrity_single_offer" in cat.legal_rules()  # classified like every other entry, never forced non-legal
    state = citation_state("integrity_single_offer", cat)
    assert state.status != "active"
    assert integrity_entry_problems(cat.integrity["integrity_single_offer"])
