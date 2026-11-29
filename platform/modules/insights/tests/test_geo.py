from collections import defaultdict

import pytest

from modules.insights.geo import (
    ALIASES, GOVERNORATES, ZONE_ALIASES, by_code, governorate_terms, resolve_governorate,
)


def test_twenty_four_unique_codes():
    assert [g.code for g in GOVERNORATES] == list(range(1, 25))
    assert len({g.fr for g in GOVERNORATES}) == 24 and len({g.ar for g in GOVERNORATES}) == 24
    assert set(ALIASES) <= set(range(1, 25))
    assert by_code(20).fr == "Sfax"
    assert ZONE_ALIASES == ()


def test_no_term_shared_by_two_governorates():
    codes = defaultdict(set)
    for words, code in governorate_terms():
        codes[words].add(code)
    assert all(len(c) == 1 for c in codes.values())
    assert len(governorate_terms()) == len(codes)
    assert {c for cs in codes.values() for c in cs} == set(range(1, 25))
    lengths = [len(w) for w, _ in governorate_terms()]
    assert lengths == sorted(lengths, reverse=True)


@pytest.mark.parametrize("value", ["صفاقس", "ولاية صفاقس", "الصفاقس", "Sfax", "SFAX", "sfax ", "Gouvernorat de Sfax"])
def test_resolves_sfax(value):
    assert resolve_governorate(value) == 20


def test_resolves_arabic_french_and_variants():
    assert resolve_governorate("Le Kef") == resolve_governorate("الكاف") == resolve_governorate("Kef") == 13
    assert resolve_governorate("Béja") == resolve_governorate("Beja") == resolve_governorate("باجة") == 5
    assert resolve_governorate("Gabes") == resolve_governorate("Gabès") == 7
    assert resolve_governorate("Medenine") == 15 and resolve_governorate("Kebili") == 12
    assert resolve_governorate("La Manouba") == resolve_governorate("Manouba") == 4
    assert resolve_governorate("Ben Arous") == 3 and resolve_governorate("Sidi Bouzid") == 18
    for g in GOVERNORATES:
        assert resolve_governorate(g.fr) == g.code and resolve_governorate(g.ar) == g.code


def test_unknown_value_resolves_to_none():
    assert resolve_governorate("Paris") is None
    assert resolve_governorate("") is None
    assert resolve_governorate(None) is None
    assert resolve_governorate("ولاية") is None
    assert resolve_governorate("Sfax Nord") is None
