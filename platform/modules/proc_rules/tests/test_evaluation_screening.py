import copy
from decimal import Decimal

import pytest

from modules.proc_rules.adapters.yaml_catalogue import Catalogue, catalogue_problems, screening_problems
from modules.proc_rules.contract import EvaluationScreening, evaluation_screening, get_catalogue
from modules.proc_rules.tests.helpers import real_catalogue


def _with(**changes) -> Catalogue:
    data = copy.deepcopy(real_catalogue().data)
    data["evaluation_screening"].update(changes)
    return Catalogue(data)


def test_shipped_section_is_to_confirm_recommendation():
    s = evaluation_screening()
    assert isinstance(s, EvaluationScreening)
    assert s.kind == "recommendation" and s.status == "to_confirm"
    assert s.article is None and s.version is None
    assert s.flags == ["to_confirm"]
    assert s.low_ratio == Decimal("0.80") and s.high_ratio == Decimal("1.20") and s.min_offers == 3


def test_ratios_are_decimal_not_float():
    s = evaluation_screening(_with(low_ratio=0.8, high_ratio=1.2))
    assert isinstance(s.low_ratio, Decimal) and isinstance(s.high_ratio, Decimal)
    assert s.low_ratio == Decimal("0.8") and s.high_ratio == Decimal("1.2")


def test_active_with_article_and_version_is_cited():
    s = evaluation_screening(_with(status="active", citation={"text": "decree", "article": "42", "version": "2014"}))
    assert s.article == "42" and s.version == "2014" and s.flags == []


def test_active_without_version_stays_to_confirm():
    s = evaluation_screening(_with(status="active", citation={"text": "decree", "article": "42"}))
    assert s.article is None and s.version is None and s.flags == ["to_confirm"]


def test_inactive_is_flagged():
    s = evaluation_screening(_with(status="inactive"))
    assert s.flags == ["to_confirm", "inactive"]


def test_missing_section_raises():
    data = copy.deepcopy(real_catalogue().data)
    del data["evaluation_screening"]
    with pytest.raises(ValueError):
        evaluation_screening(Catalogue(data))


def test_invalid_section_raises():
    with pytest.raises(ValueError):
        evaluation_screening(_with(min_offers=2))


@pytest.mark.parametrize("changes", [
    {"low_ratio": 1}, {"low_ratio": 0}, {"low_ratio": "x"}, {"high_ratio": 1}, {"min_offers": 2},
    {"min_offers": "3"}, {"kind": "legal"}, {"kind": "bogus"},
])
def test_screening_problems(changes):
    assert screening_problems(_with(**changes).evaluation_screening) != []
    assert catalogue_problems(_with(**changes)) != []


def test_legal_kind_with_article_is_valid():
    ok = _with(kind="legal", citation={"text": "decree", "article": "42"})
    assert screening_problems(ok.evaluation_screening) == []


def test_shipped_catalogue_has_no_problems():
    assert catalogue_problems(get_catalogue()) == []
