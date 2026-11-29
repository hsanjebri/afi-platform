"""Settings floors and ceilings, the schedule, the concept key parser and the required evaluator."""
import inspect

import pytest
from pydantic import ValidationError

from modules.dalila_learning import contract
from modules.dalila_learning.contract import ConceptRef
from modules.dalila_learning.settings import DalilaLearningSettings, get_dalila_learning_settings

PREFIX = "DALILA_LEARNING_"


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_dalila_learning_settings.cache_clear()
    yield
    get_dalila_learning_settings.cache_clear()


def _clear(monkeypatch):
    for name in ("STORE", "MIN_CONVERSATIONS", "MIN_DATES", "MIN_CONSISTENCY", "MAX_PUBLICATIONS", "RETENTION_DAYS",
                 "NIGHT_HOUR", "NIGHT_MINUTE", "STALE_RUN_MINUTES"):
        monkeypatch.delenv(PREFIX + name, raising=False)


def test_defaults(monkeypatch):
    _clear(monkeypatch)
    settings = DalilaLearningSettings(_env_file=None)
    assert settings.store == "db"
    assert (settings.min_conversations, settings.min_dates, settings.min_consistency) == (5, 2, 0.8)
    assert (settings.max_publications, settings.retention_days) == (10, 30)
    assert (settings.night_hour, settings.night_minute, settings.stale_run_minutes) == (3, 15, 60)


@pytest.mark.parametrize("field, refused, accepted", [
    ("min_conversations", 4, 5),
    ("min_conversations", 101, 100),
    ("min_dates", 1, 2),
    ("min_dates", 31, 30),
    ("max_publications", 11, 10),
    ("max_publications", 0, 1),
    ("min_consistency", 0.79, 0.8),
    ("min_consistency", 1.01, 1.0),
    ("retention_days", 1, 2),
    ("retention_days", 91, 90),
    ("night_hour", 24, 23),
    ("night_hour", -1, 0),
    ("night_minute", 60, 59),
    ("night_minute", -1, 0),
    ("stale_run_minutes", 4, 5),
    ("stale_run_minutes", 721, 720),
])
def test_safeguard_floors(field, refused, accepted):
    with pytest.raises(ValidationError):
        DalilaLearningSettings(_env_file=None, **{field: refused})
    assert getattr(DalilaLearningSettings(_env_file=None, **{field: accepted}), field) == accepted


def test_floor_refused_from_the_environment(monkeypatch):
    monkeypatch.setenv(PREFIX + "MIN_CONVERSATIONS", "4")
    with pytest.raises(ValidationError):
        DalilaLearningSettings(_env_file=None)


def test_night_schedule_default_and_override(monkeypatch):
    _clear(monkeypatch)
    assert contract.night_schedule() == (3, 15)
    monkeypatch.setenv(PREFIX + "NIGHT_HOUR", "4")
    monkeypatch.setenv(PREFIX + "NIGHT_MINUTE", "45")
    get_dalila_learning_settings.cache_clear()
    assert contract.night_schedule() == (4, 45)


@pytest.mark.parametrize("key, expected", [
    ("governorate:10", ("governorate", 10)),
    ("zone:1", ("zone", 1)),
    ("zone:any", None),
    ("lot:5", None),
    ("flow:restart", None),
    ("governorate:0", None),
    ("governorate:x", None),
    ("governorate:-1", None),
    ("governorate", None),
    ("", None),
])
def test_from_choice_key(key, expected):
    concept = ConceptRef.from_choice_key(key)
    if expected is None:
        assert concept is None
    else:
        assert concept == ConceptRef(kind=expected[0], code=expected[1])
        assert concept.key == key


def test_concept_code_is_at_least_one():
    with pytest.raises(ValidationError):
        ConceptRef(kind="zone", code=0)


def test_run_night_requires_an_evaluator():
    parameter = inspect.signature(contract.run_night).parameters["evaluate"]
    assert parameter.default is inspect.Parameter.empty
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
