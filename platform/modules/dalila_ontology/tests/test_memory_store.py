import threading
import urllib.request

import pytest
import rdflib.plugins.sparql

from modules.dalila_ontology.adapters.memory import MemoryStore
from modules.dalila_ontology.contract import GRAPH_IRI, AskResult, SelectResult
from modules.dalila_ontology.sparql import prepare

EX = "https://example.invalid/"


def _nt(prefix: str, count: int) -> bytes:
    return "".join(f"<{EX}{prefix}{i}> <{EX}p> <{EX}o> .\n" for i in range(count)).encode()


def _subjects(store: MemoryStore, max_rows: int = 5000) -> set[str]:
    result = store.query(prepare("SELECT ?s WHERE { ?s <https://example.invalid/p> ?o }"), max_rows=max_rows)
    assert isinstance(result, SelectResult)
    return {row["s"].value for row in result.rows}


def test_replace_then_select():
    store = MemoryStore()
    store.replace_graph(GRAPH_IRI, _nt("a", 3))
    assert _subjects(store) == {f"{EX}a{i}" for i in range(3)}
    ask = store.query(prepare(f"ASK {{ <{EX}a0> ?p ?o }}"), max_rows=10)
    assert isinstance(ask, AskResult) and ask.value is True
    assert store.ping() is True


def test_second_replace_removes_old_triples():
    store = MemoryStore()
    store.replace_graph(GRAPH_IRI, _nt("a", 3))
    store.replace_graph(GRAPH_IRI, _nt("b", 2))
    assert _subjects(store) == {f"{EX}b{i}" for i in range(2)}


def test_row_cap_and_truncated():
    store = MemoryStore()
    query = prepare("SELECT ?s WHERE { ?s <https://example.invalid/p> ?o }")
    store.replace_graph(GRAPH_IRI, _nt("a", 1001))
    result = store.query(query, max_rows=1000)
    assert len(result.rows) == 1000 and result.truncated is True
    store.replace_graph(GRAPH_IRI, _nt("a", 1000))
    result = store.query(query, max_rows=1000)
    assert len(result.rows) == 1000 and result.truncated is False


def test_internal_read_path_has_no_row_cap():
    store = MemoryStore()
    store.replace_graph(GRAPH_IRI, _nt("a", 1201))
    result = store.query_internal(prepare("SELECT ?s WHERE { ?s <https://example.invalid/p> ?o }"))
    assert len(result.rows) == 1201 and result.truncated is False


def test_concurrent_reader_sees_old_or_new_never_a_mix():
    store = MemoryStore()
    old = {f"{EX}a{i}" for i in range(200)}
    new = {f"{EX}b{i}" for i in range(200)}
    store.replace_graph(GRAPH_IRI, _nt("a", 200))
    stop = threading.Event()
    seen: list[set[str]] = []

    def reader():
        while not stop.is_set():
            seen.append(_subjects(store))

    thread = threading.Thread(target=reader)
    thread.start()
    for i in range(10):
        store.replace_graph(GRAPH_IRI, _nt("b" if i % 2 == 0 else "a", 200))
    stop.set()
    thread.join()
    assert seen
    assert all(s == old or s == new for s in seen)


def test_never_loads_remote_graphs(monkeypatch):
    assert rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS is False

    def fail(*args, **kwargs):
        pytest.fail("a URL was opened")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fail)
    store = MemoryStore()
    store.replace_graph(GRAPH_IRI, _nt("a", 3))
    from modules.dalila_ontology.sparql import PreparedQuery

    hand_built = PreparedQuery(text=f"SELECT * FROM <{EX}probe> WHERE {{ ?s ?p ?o }}", form="select")
    result = store.query(hand_built, max_rows=10)
    assert result.rows == []


def test_query_internal_accepts_timeout_s():
    store = MemoryStore()
    result = store.query_internal(prepare("SELECT ?s WHERE { ?s <https://example.invalid/p> ?o }"), timeout_s=0.5)
    assert result.rows == []
