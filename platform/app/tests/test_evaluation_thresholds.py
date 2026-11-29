"""Seuil dérivé des réponses mesurées : bornes de précision et d'effectif (#24)."""
import pytest

from app.evaluation.thresholds import Derived, Sample, derive_threshold


def ok(p: float, n: int) -> list[Sample]:
    return [Sample(p, True) for _ in range(n)]


def bad(p: float, n: int) -> list[Sample]:
    return [Sample(p, False) for _ in range(n)]


def test_precision_exactly_090_accepted():
    derived = derive_threshold(ok(0.8, 9) + bad(0.8, 1))
    assert derived == Derived(value=0.8, accepted=10, correct=9, precision=0.9)


def test_precision_0899_rejected():
    # 89 correct out of 99 accepted is 0.8989...: below the target, whatever the size
    assert derive_threshold(ok(0.8, 89) + bad(0.8, 10)) is None
    assert derive_threshold(ok(0.8, 90) + bad(0.8, 10)) is not None  # 90/100 = 0.90 exactly


def test_exactly_10_accepted_ok():
    assert derive_threshold(ok(0.9, 10)).accepted == 10


def test_9_accepted_returns_none():
    assert derive_threshold(ok(0.9, 9)) is None
    assert derive_threshold(ok(0.9, 9), min_accepted=9).accepted == 9


def test_smallest_value_chosen():
    samples = ok(0.95, 10) + ok(0.6, 10) + bad(0.3, 5)
    derived = derive_threshold(samples)
    assert derived.value == 0.6 and derived.accepted == 20  # 0.3 admits 5 wrong answers: 20/25 = 0.8


def test_no_value_meets_target_returns_none():
    assert derive_threshold(ok(0.9, 8) + bad(0.9, 4)) is None


def test_ties_on_probability_are_accepted_together():
    # the 0.7 answers cannot be split: accepting one accepts all 12, and 3 wrong ones make 9/12 = 0.75
    assert derive_threshold(ok(0.7, 9) + bad(0.7, 3) + ok(0.9, 10)).value == 0.9


def test_value_is_accepted_at_equality():
    derived = derive_threshold(ok(0.5, 10))
    assert derived.value == 0.5 and derived.accepted == 10  # p == value counts as accepted


def test_empty_samples_none():
    assert derive_threshold([]) is None


def test_zero_probability_is_never_a_threshold():
    assert derive_threshold(ok(0.0, 20)) is None


def test_invalid_inputs_refused():
    with pytest.raises(ValueError):
        Sample(1.0001, True)
    with pytest.raises(ValueError):
        derive_threshold(ok(0.9, 10), target="0")
    with pytest.raises(ValueError):
        derive_threshold(ok(0.9, 10), min_accepted=0)


def test_decide_items_are_closed_choices_of_public_or_internal_text():
    from pydantic import ValidationError

    from app.evaluation.models import DecideItem, TASKS_BY_PRODUCT

    good = {"id": "d.01", "text": "bonjour", "level": "public", "options": ["fr", "en"], "expected": "fr"}
    assert DecideItem.model_validate(good).expected == "fr"
    for broken in ({"level": "confidential"}, {"expected": "de"}, {"options": ["fr", "fr"]},
                   {"text": "  "}, {"options": ["fr"]}):
        with pytest.raises(ValidationError):
            DecideItem.model_validate({**good, **broken})
    assert all("decide" in tasks for tasks in TASKS_BY_PRODUCT.values())
