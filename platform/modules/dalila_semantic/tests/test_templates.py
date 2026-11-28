import pytest
from rdflib import RDF, Graph, Literal, URIRef
from rdflib.namespace import XSD

from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE, OntologyChanged, SelectResult, StoreUnavailable, Term
from modules.dalila_semantic.contract import MAX_FEATURES, InputRefused, SemanticUnavailable
from modules.dalila_semantic.templates import TEMPLATES, zones_for
from modules.dalila_semantic.tests.fakes import FakeOntology, VERSION_A, VERSION_B, make_ports, version

PORT = INDIVIDUALS + "kind/port"
AIRPORT = INDIVIDUALS + "kind/airport"
BANK = INDIVIDUALS + "service/bank"


def _rows(*codes: object, truncated: bool = False, kind: str = "literal") -> SelectResult:
    return SelectResult(variables=["code"], truncated=truncated, rows=[
        {"code": Term(kind=kind, value=str(code), lang=None, datatype=None)} for code in codes])


def _ports(answers: dict, states=None, **kw):
    onto = FakeOntology(states or [(version(), [], {})], select_answers=answers, **kw)
    return make_ports(ontology=onto), onto


def test_template_prefix_is_the_ontology_namespace():
    first = TEMPLATES["zones_with_concept"].splitlines()[0]
    assert first == f"PREFIX dal: <{NAMESPACE}>"
    assert set(TEMPLATES) == {"zones_with_concept"}


def test_template_on_a_local_graph():
    graph = Graph()
    dal = lambda name: URIRef(NAMESPACE + name)  # noqa: E731
    links = {1: [("hasInfrastructureInfo", PORT), ("hasInfrastructureInfo", AIRPORT)],
             2: [("hasInfrastructureInfo", PORT), ("hasServiceInfo", BANK)],
             3: [("hasServiceInfo", BANK)]}
    for code, edges in links.items():
        zone = URIRef(f"{INDIVIDUALS}zone/{code}")
        graph.add((zone, RDF.type, dal("Zone")))
        graph.add((zone, dal("zoneCode"), Literal(code, datatype=XSD.integer)))
        for prop, target in edges:
            graph.add((zone, dal(prop), URIRef(target)))
    query = TEMPLATES["zones_with_concept"] + f"\nVALUES (?concept) {{ (<{PORT}>) }}"
    assert [int(row[0]) for row in graph.query(query)] == [1, 2]
    query = TEMPLATES["zones_with_concept"] + f"\nVALUES (?concept) {{ (<{BANK}>) }}"
    assert [int(row[0]) for row in graph.query(query)] == [2, 3]


def test_intersection():
    ports, onto = _ports({PORT: _rows(3, 1, 2), BANK: _rows(2, 3, 9)})
    result = zones_for([PORT, BANK], ports)
    assert result.zone_codes == [2, 3]
    assert result.features == [PORT, BANK]
    assert result.version == VERSION_A and result.truncated is False
    assert onto.count("select") == 2
    for name, (query, bindings) in [c for c in onto.calls if c[0] == "select"]:
        assert query == TEMPLATES["zones_with_concept"]
    assert [b for _, (_, b) in [c for c in onto.calls if c[0] == "select"]] == [{"concept": PORT}, {"concept": BANK}]


def test_feature_validation():
    ports, _ = _ports({})
    for bad in (NAMESPACE + "Zone", INDIVIDUALS + "zone/1", "https://elsewhere.invalid/kind/port"):
        with pytest.raises(InputRefused) as info:
            zones_for([PORT, bad], ports)
        assert info.value.reason == "feature"
    with pytest.raises(InputRefused) as info:
        zones_for([], ports)
    assert info.value.reason == "empty"
    many = [f"{INDIVIDUALS}kind/k{i}" for i in range(MAX_FEATURES + 1)]
    assert zones_for(many[:MAX_FEATURES], ports).zone_codes == []
    with pytest.raises(InputRefused) as info:
        zones_for(many, ports)
    assert info.value.reason == "too_many"
    ports, onto = _ports({PORT: _rows(1)})
    result = zones_for([PORT, PORT, PORT], ports)
    assert result.features == [PORT] and result.zone_codes == [1] and onto.count("select") == 1


def test_version_change_between_reads():
    ports, _ = _ports({PORT: _rows(1)}, states=[(version(VERSION_A), [], {}), (version(VERSION_B), [], {})],
                      switch_after={2: 1})
    with pytest.raises(SemanticUnavailable) as info:
        zones_for([PORT], ports)
    assert info.value.reason == "ontology_changed"


def test_store_unavailable():
    ports, _ = _ports({PORT: StoreUnavailable("store_unavailable")})
    with pytest.raises(SemanticUnavailable) as info:
        zones_for([PORT], ports)
    assert info.value.reason == "store_unavailable"
    ports, _ = _ports({}, error=OntologyChanged("ontology_changed"))
    with pytest.raises(SemanticUnavailable) as info:
        zones_for([PORT], ports)
    assert info.value.reason == "ontology_changed"
    ports, _ = _ports({}, states=[(None, [], {})])
    with pytest.raises(SemanticUnavailable) as info:
        zones_for([PORT], ports)
    assert info.value.reason == "ontology_not_loaded"


def test_bad_row():
    for answer in (_rows("abc"), _rows(1, kind="iri"), SelectResult(variables=[], rows=[{}], truncated=False)):
        ports, _ = _ports({PORT: answer})
        with pytest.raises(SemanticUnavailable) as info:
            zones_for([PORT], ports)
        assert info.value.reason == "bad_row"


def test_truncated_propagates():
    ports, _ = _ports({PORT: _rows(1, 2), BANK: _rows(2, truncated=True)})
    assert zones_for([PORT, BANK], ports).truncated is True
