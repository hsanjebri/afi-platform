from rdflib import RDF, Graph, Literal, URIRef
from rdflib.namespace import SKOS

from modules.dalila_ontology import service
from modules.dalila_ontology.abox import ZoneFacts
from modules.dalila_ontology.adapters.memory import MemoryStore
from modules.dalila_ontology.contract import GRAPH_IRI, NAMESPACE, ConsistencyReport, SelectResult

LOT = URIRef(NAMESPACE + "Lot")
WORDS = {"9at3a": "aeb-Latn", "terrain": "fr", "plot": "en", "أرض": "ar"}


class FakeReader:
    def import_run(self):
        return "run-fake"

    def zones(self):
        return [
            ZoneFacts(code=1, name_fr="Zone Fake Alpha", name_ar="منطقة وهمية", amenities=(), service_categories=()),
            ZoneFacts(code=2, name_fr="Zone Fake Beta", name_ar=None, amenities=(), service_categories=()),
        ]


def _consistent(graph):
    return ConsistencyReport(consistent=True, reasoner="hermit", seconds=0.0)


def test_one_query_links_the_four_words_to_lot():
    store = MemoryStore()
    service.rebuild(store=store, reader=FakeReader(), reasoner=_consistent)
    query = (service._QUERIES / "same_concept.rq").read_text(encoding="utf-8")
    result = service.select(query, store=store)
    assert isinstance(result, SelectResult)
    assert len(result.rows) == 1
    assert result.rows[0]["concept"].value == str(LOT)
    assert result.rows[0]["words"].value == "4"
    words = ", ".join('"' + w + '"' for w in WORDS)
    labels = service.select(
        "PREFIX skos: <http://www.w3.org/2004/02/skos/core#> SELECT ?label WHERE { "
        f"<{LOT}> skos:prefLabel|skos:altLabel ?label . FILTER(STR(?label) IN ({words})) }}", store=store)
    assert {(row["label"].value, row["label"].lang) for row in labels.rows} >= set(WORDS.items())
    assert service.verify_same_concept(store=store) is True


def test_verify_false_when_a_word_is_missing():
    store = MemoryStore()
    graph = Graph()
    for word, lang in WORDS.items():
        if word != "plot":
            graph.add((LOT, SKOS.altLabel, Literal(word, lang=lang)))
    graph.add((LOT, RDF.type, URIRef("http://www.w3.org/2002/07/owl#Class")))
    store.replace_graph(GRAPH_IRI, graph.serialize(format="nt", encoding="utf-8"))
    assert service.verify_same_concept(store=store) is False
    assert service.verify_same_concept(store=MemoryStore()) is False


