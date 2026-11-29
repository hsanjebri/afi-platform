"""The learned-synonym overlay in the exact pass: published synonyms match, staged ones only for their own run."""
import logging

import pytest

from modules.dalila_ontology.contract import NAMESPACE
from modules.dalila_semantic import catalogue, mapping
from modules.dalila_semantic.tests.fakes import (
    VERSION_A, FakeOntology, FakeRetrieval, FakeStateStore, concept, index_state, make_ports, version,
)


@pytest.fixture(autouse=True)
def _fresh_cache():
    catalogue.reset()
    yield
    catalogue.reset()


ZONE = NAMESPACE + "ZoneTres"


class Overlay:
    """What dalila_learning.lookup answers: published word -> IRIs, staged (run, word) -> IRIs."""

    def __init__(self, published=None, staged=None, error: Exception | None = None):
        self.published = published or {}
        self.staged = staged or {}
        self.error = error
        self.calls: list[tuple[str, str | None]] = []

    def __call__(self, gram, *, staged_run=None):
        self.calls.append((gram, staged_run))
        if self.error:
            raise self.error
        found = list(self.published.get(gram, []))
        if staged_run is not None:
            found += self.staged.get((staged_run, gram), [])
        return found


def ports(overlay):
    zone = concept("ZoneTres", fr="Zone Trois", kind="individual", class_iri=NAMESPACE + "Zone", zone_code=3)
    ontology = FakeOntology([(version(), [zone], {})])
    return make_ports(ontology=ontology, retrieval=FakeRetrieval(), state=FakeStateStore(index_state(VERSION_A)),
                      learning_lookup=overlay)


def run(text, overlay, **kw):
    return mapping.map_concepts(text, None, ports(overlay), **kw)


def test_a_published_synonym_gives_an_exact_match():
    result = run("lac2", Overlay(published={"lac2": [ZONE]}))
    assert [(m.iri, m.how, m.probability) for m in result.matched] == [(ZONE, "exact", None)]
    assert result.status == "ok" or result.status == "degraded"


def test_the_overlay_is_read_in_a_longer_sentence():
    result = run("je cherche un terrain au lac2 svp", Overlay(published={"lac2": [ZONE]}))
    assert [m.iri for m in result.matched] == [ZONE]


def test_a_staged_synonym_is_invisible_without_its_run():
    overlay = Overlay(staged={("run-1", "lac2"): [ZONE]})
    assert run("lac2", overlay).matched == []
    assert run("lac2", overlay, staged_run="run-2").matched == []


def test_a_staged_synonym_is_visible_to_its_run():
    overlay = Overlay(staged={("run-1", "lac2"): [ZONE]})
    result = run("lac2", overlay, staged_run="run-1")
    assert [(m.iri, m.how) for m in result.matched] == [(ZONE, "exact")]


def test_an_overlay_iri_absent_from_the_catalogue_is_skipped():
    result = run("lac2", Overlay(published={"lac2": [NAMESPACE + "GoneZone"]}))
    assert result.matched == []


def test_an_overlay_store_failure_does_not_break_mapping(caplog):
    with caplog.at_level(logging.WARNING):
        result = run("lac2", Overlay(error=RuntimeError("postgresql://user:secret@host/db")))
    assert result.matched == [] and result.status in ("ok", "degraded")
    assert "RuntimeError" in caplog.text and "secret" not in caplog.text


def test_a_withdrawn_synonym_is_not_matched():
    overlay = Overlay(published={"lac2": [ZONE]})
    assert len(run("lac2", overlay).matched) == 1
    overlay.published.clear()                  # undo: the next turn no longer understands the word
    assert run("lac2", overlay).matched == []


def test_one_concept_is_matched_once():
    result = run("lac2", Overlay(published={"lac2": [ZONE, ZONE]}))
    assert len(result.matched) == 1
