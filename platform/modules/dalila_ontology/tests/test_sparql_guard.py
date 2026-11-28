import pytest
from rdflib.plugins.sparql import prepareQuery

from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE, QueryRefused
from modules.dalila_ontology.sparql import prepare

SELECT = "SELECT * WHERE { ?s ?p ?o }"


@pytest.mark.parametrize("query", [
    "INSERT DATA { <https://example.invalid/a> <https://example.invalid/b> <https://example.invalid/c> }",
    "DELETE WHERE { ?s ?p ?o }",
    "LOAD <https://example.invalid/g>",
    "CLEAR ALL",
])
def test_update_refused(query):
    with pytest.raises(QueryRefused) as err:
        prepare(query)
    assert err.value.reason == "not_a_query"


def test_service_top_level_refused():
    with pytest.raises(QueryRefused) as err:
        prepare("SELECT * WHERE { SERVICE <https://example.invalid/s> { ?s ?p ?o } }")
    assert err.value.reason == "service"


def test_service_nested_in_optional_refused():
    query = "SELECT * WHERE { ?s ?p ?o OPTIONAL { SERVICE <https://example.invalid/s> { ?s ?p ?x } } }"
    with pytest.raises(QueryRefused) as err:
        prepare(query)
    assert err.value.reason == "service"


def test_from_refused():
    with pytest.raises(QueryRefused) as err:
        prepare("SELECT * FROM <https://example.invalid/probe> WHERE { ?s ?p ?o }")
    assert err.value.reason == "dataset_clause"


def test_from_named_refused():
    with pytest.raises(QueryRefused) as err:
        prepare("SELECT * FROM NAMED <https://example.invalid/probe> WHERE { ?s ?p ?o }")
    assert err.value.reason == "dataset_clause"


@pytest.mark.parametrize("query", [
    "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
    "DESCRIBE <https://example.invalid/a>",
])
def test_construct_and_describe_refused(query):
    with pytest.raises(QueryRefused) as err:
        prepare(query)
    assert err.value.reason == "form"


def test_length_cap():
    pad = " " * (20_000 - len(SELECT))
    assert prepare(SELECT + pad).form == "select"
    with pytest.raises(QueryRefused) as err:
        prepare(SELECT + pad + " ")
    assert err.value.reason == "too_long"


def test_binding_name_refused():
    with pytest.raises(QueryRefused) as err:
        prepare(SELECT, {"x y": "v"})
    assert err.value.reason == "binding_name"


def test_binding_value_type_refused():
    with pytest.raises(QueryRefused) as err:
        prepare(SELECT, {"x": 1.5})  # type: ignore[dict-item]
    assert err.value.reason == "binding_value"


def test_hostile_literal_binding_stays_one_literal():
    prepared = prepare("SELECT * WHERE { ?s ?p ?x }", {"x": '"} ; DROP ALL ; {"'})
    assert prepared.form == "select"
    assert prepareQuery(prepared.text).algebra.name == "SelectQuery"
    assert prepared.text.count("VALUES") == 1


def test_iri_and_int_bindings():
    text = prepare(SELECT, {"a": NAMESPACE + "Lot", "b": INDIVIDUALS + "zone/1", "c": 7, "d": "plain"}).text
    assert f"<{NAMESPACE}Lot>" in text
    assert f"<{INDIVIDUALS}zone/1>" in text
    assert "7" in text and '"plain"' in text


def test_service_smuggled_in_binding_stays_literal():
    prepared = prepare(SELECT, {"x": "SERVICE <https://example.invalid/s> {}"})
    assert prepared.form == "select"


def test_accepts_select_and_ask_with_and_without_values():
    assert prepare(SELECT).form == "select"
    assert prepare("ASK { ?s ?p ?o }").form == "ask"
    assert prepare(SELECT, {"s": NAMESPACE + "Lot"}).form == "select"
    assert prepare("ASK { ?s ?p ?o }", {"s": NAMESPACE + "Lot"}).form == "ask"
    assert prepare("SELECT * WHERE { ?s ?p ?o } VALUES ?s { <https://example.invalid/a> }").form == "select"
