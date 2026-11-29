import logging

import pytest

from modules.dalila_learning import contract, store
from modules.dalila_learning.contract import concept_for_zone, lookup
from modules.dalila_learning.tests.learning_helpers import FakeProbe, feed, install_zones, night


@pytest.fixture(autouse=True)
def _zones(monkeypatch):
    install_zones(monkeypatch)


def test_a_published_synonym_is_returned():
    feed("lac2", 3, 5)
    night(FakeProbe())
    assert lookup("lac2") == [concept_for_zone(3)]
    assert lookup("  LAC2 ") == [concept_for_zone(3)]       # normalized like the matcher


def test_an_unknown_term_gives_nothing():
    assert lookup("lac2") == []


def test_a_staged_synonym_is_only_returned_for_its_run():
    feed("lac2", 3, 5)
    seen = {}
    night(FakeProbe(on_score=lambda run: seen.update(
        none=lookup("lac2"), own=lookup("lac2", staged_run=run), wrong=lookup("lac2", staged_run="x"))))
    assert seen == {"none": [], "own": [concept_for_zone(3)], "wrong": []}


def test_a_store_failure_returns_no_synonym(monkeypatch, caplog):
    class Broken:
        def lookup(self, term, staged_run):
            raise RuntimeError("postgresql://user:secret@host/db")

    monkeypatch.setattr(store, "store", lambda: Broken())
    with caplog.at_level(logging.WARNING):
        assert contract.lookup("lac2") == []
    assert "RuntimeError" in caplog.text and "secret" not in caplog.text
