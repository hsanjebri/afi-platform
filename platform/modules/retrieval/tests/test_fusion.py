import pytest

from modules.retrieval.fusion import rrf

A, B, C, D = ("a", 0), ("b", 0), ("c", 0), ("d", 1)


def test_single_list_keeps_order():
    assert [k for k, _ in rrf([[C, A, B]])] == [C, A, B]


def test_key_in_both_lists_beats_key_in_one():
    out = [k for k, _ in rrf([[A, B], [C, B]])]
    assert out[0] == B


def test_exact_score_value():
    assert rrf([[A], [A]], k_const=60) == [(A, pytest.approx(2 / 61))]


def test_duplicate_in_one_list_counts_once():
    out = dict(rrf([[A, A, B]]))
    assert out[A] == pytest.approx(1 / 61)
    assert out[B] == pytest.approx(1 / 63)  # positional rank 3; the repeat adds nothing


def test_ties_broken_by_key():
    assert [k for k, _ in rrf([[D], [A]])] == [A, D]


def test_empty_lists_give_empty_result():
    assert rrf([]) == []
    assert rrf([[], []]) == []


def test_result_independent_of_list_order():
    x, y = [A, B, C], [C, D, A]
    assert rrf([x, y]) == rrf([y, x])
