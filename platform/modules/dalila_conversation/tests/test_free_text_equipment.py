"""« quelles zones avec un port ? » is answered from `dalila_semantic.zones_for` (#29, #297)."""
from modules.dalila_conversation import answers
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask
from modules.dalila_semantic import contract as semantic


def _mapping(status="ok", iris=("http://ex/port",)):
    matched = [semantic.MappedConcept(iri=iri, kind="individual", class_iri=None, class_name="Port", label="port",
                                      labels={}, how="exact", probability=None, zone_code=None, tool_kind=None,
                                      service_category=None, amenity_ids=[]) for iri in iris]
    return semantic.ConceptMapping(status=status, version="v1", matched=matched, suggestions=[], reasons=[])


def _tools(monkeypatch, mapping, zones=(1, 3), truncated=False):
    seen = []
    monkeypatch.setattr(answers.semantic, "map_concepts", lambda text, **_: mapping)

    def zones_for(features):
        seen.append(list(features))
        return semantic.ZoneSelection(version="v1", features=list(features), zone_codes=list(zones),
                                      truncated=truncated)

    monkeypatch.setattr(answers.semantic, "zones_for", zones_for)
    return seen


def test_zones_come_from_the_tool_with_their_recorded_names(monkeypatch):
    seen = _tools(monkeypatch, _mapping())
    reply, _ = ask("quelles zones avec un port ?", state=STEPS["governorate"], language="fr")
    assert seen == [["http://ex/port"]]
    assert (reply.outcome, reply.route) == ("answered", "equipment")
    assert "Zone du port (1)" in reply.text and "Zone 3 (3)" in reply.text


def test_no_matching_zone_is_said(monkeypatch):
    _tools(monkeypatch, _mapping(), zones=())
    reply, _ = ask("quelles zones avec un port ?", state=STEPS["zone"], language="fr")
    assert reply.outcome == "answered" and "Aucune zone" in reply.text


def test_an_unrecognised_equipment_is_asked(monkeypatch):
    seen = _tools(monkeypatch, _mapping(iris=()))
    reply, _ = ask("quelles zones avec un truc ?", state=STEPS["zone"], language="fr")
    assert reply.outcome == "question" and seen == []


def test_the_list_is_cut_at_eight_zones_and_says_so(monkeypatch):
    _tools(monkeypatch, _mapping(), zones=tuple(range(1, 10)))
    reply, _ = ask("quelles zones avec un port ?", state=STEPS["zone"], language="fr")
    assert "tronquée" in reply.text and "8" in reply.text and "9" not in reply.text


def test_an_ontology_outage_is_a_fallback_not_an_empty_answer(monkeypatch):
    _tools(monkeypatch, _mapping("unavailable"))
    reply, _ = ask("quelles zones avec un port ?", state=STEPS["zone"], language="fr")
    assert reply.outcome == "fallback"
    monkeypatch.setattr(answers.semantic, "zones_for", lambda features: (_ for _ in ()).throw(semantic.SemanticUnavailable("x")))
    monkeypatch.setattr(answers.semantic, "map_concepts", lambda text, **_: _mapping())
    reply, _ = ask("quelles zones avec un port ?", state=STEPS["zone"], language="fr")
    assert reply.outcome == "fallback"
