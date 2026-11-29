import pytest
from pydantic import ValidationError

from modules.dalila_learning.settings import DalilaLearningSettings


def make(**kw):
    return DalilaLearningSettings(_env_file=None, **kw)


def test_the_defaults_are_the_bounds():
    s = make()
    assert (s.min_conversations, s.min_dates, s.max_publications) == (5, 2, 10)
    assert (s.consistency.numerator, s.consistency.denominator) == (2, 3)


def test_settings_refuse_four_conversations():
    with pytest.raises(ValidationError):
        make(min_conversations=4)


def test_settings_refuse_one_date():
    with pytest.raises(ValidationError):
        make(min_dates=1)


def test_settings_refuse_eleven_publications():
    with pytest.raises(ValidationError):
        make(max_publications=11)


def test_settings_refuse_a_weaker_consistency():
    with pytest.raises(ValidationError):
        make(consistency_min=0.6)
    assert make(consistency_min=2 / 3).consistency.denominator == 3


def test_settings_may_only_tighten():
    s = make(min_conversations=6, min_dates=3, max_publications=5, consistency_min=0.8)
    assert (s.min_conversations, s.min_dates, s.max_publications) == (6, 3, 5)
    assert s.consistency.numerator * 5 == s.consistency.denominator * 4


def test_the_environment_cannot_weaken_them(monkeypatch):
    monkeypatch.setenv("DALILA_LEARNING_MIN_CONVERSATIONS", "1")
    with pytest.raises(ValidationError):
        DalilaLearningSettings(_env_file=None)
