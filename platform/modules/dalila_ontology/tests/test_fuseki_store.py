import json
import socket
import time
import urllib.parse

import pytest

from modules.dalila_ontology.adapters import fuseki as fuseki_module
from modules.dalila_ontology.adapters.fuseki import FusekiStore
from modules.dalila_ontology.contract import AskResult, SelectResult, StoreUnavailable
from modules.dalila_ontology.sparql import PreparedQuery
from modules.dalila_ontology.tests.fake_fuseki import FakeFuseki, Reply

GRAPH = "https://afi-platform.invalid/dalila/graph/ontology"
SELECT = PreparedQuery(text="SELECT ?s WHERE { ?s ?p ?o }", form="select")
ASK = PreparedQuery(text="ASK { ?s ?p ?o }", form="ask")


@pytest.fixture
def fake():
    server = FakeFuseki().start()
    yield server
    server.stop()


def _store(fake: FakeFuseki, query_s: float = 5, load_s: float = 5, health_s: float = 5) -> FusekiStore:
    return FusekiStore(fake.base_url, query_s, load_s, health_s)


def _results(bindings: list[dict], variables=("s",)) -> bytes:
    return json.dumps({"head": {"vars": list(variables)}, "results": {"bindings": bindings}}).encode()


def test_replace_is_one_put_of_the_whole_graph(fake):
    fake.replies = [Reply(status=204)]
    data = b"<http://x.invalid/a> <http://x.invalid/b> <http://x.invalid/c> .\n" * 3
    _store(fake).replace_graph(GRAPH, data)
    assert len(fake.requests) == 1
    request = fake.requests[0]
    assert request.method == "PUT"
    assert request.path == "/ds/data"
    assert urllib.parse.parse_qs(request.query) == {"graph": [GRAPH]}
    assert request.headers["content-type"] == "application/n-triples; charset=utf-8"
    assert request.body == data


def test_failed_put_raises(fake):
    fake.replies = [Reply(status=500, body=b"boom")]
    with pytest.raises(StoreUnavailable) as info:
        _store(fake).replace_graph(GRAPH, b"")
    assert info.value.reason == "bad_status"
    assert len(fake.requests) == 1


def test_select_parses_iri_literal_lang_and_datatype(fake):
    fake.replies = [Reply(body=_results([
        {
            "s": {"type": "uri", "value": "http://x.invalid/a"},
            "l": {"type": "literal", "value": "terrain", "xml:lang": "fr"},
            "n": {"type": "literal", "value": "7", "datatype": "http://www.w3.org/2001/XMLSchema#integer"},
            "b": {"type": "bnode", "value": "b0"},
        },
        {"s": {"type": "uri", "value": "http://x.invalid/b"}},
    ], variables=("s", "l", "n", "b")))]
    result = _store(fake).query(SELECT, max_rows=10)
    assert isinstance(result, SelectResult)
    assert result.variables == ["s", "l", "n", "b"]
    assert result.truncated is False
    row = result.rows[0]
    assert (row["s"].kind, row["s"].value) == ("iri", "http://x.invalid/a")
    assert (row["l"].kind, row["l"].value, row["l"].lang, row["l"].datatype) == ("literal", "terrain", "fr", None)
    assert row["n"].datatype == "http://www.w3.org/2001/XMLSchema#integer"
    assert row["b"].kind == "bnode"
    request = fake.requests[0]
    assert request.method == "POST" and request.path == "/ds/sparql"
    assert request.headers["accept"] == "application/sparql-results+json"
    assert urllib.parse.parse_qs(request.body.decode())["query"] == [SELECT.text]


def test_select_truncates_only_on_the_public_path(fake):
    rows = [{"s": {"type": "uri", "value": f"http://x.invalid/{i}"}} for i in range(5)]
    fake.replies = [Reply(body=_results(rows))]
    store = _store(fake)
    cut = store.query(SELECT, max_rows=3)
    assert len(cut.rows) == 3 and cut.truncated is True
    full = store.query_internal(SELECT)
    assert len(full.rows) == 5 and full.truncated is False
    exact = store.query(SELECT, max_rows=5)
    assert len(exact.rows) == 5 and exact.truncated is False


def test_ask_result(fake):
    fake.replies = [Reply(body=b'{"head": {}, "boolean": true}'), Reply(body=b'{"head": {}, "boolean": false}')]
    store = _store(fake)
    assert store.query(ASK, max_rows=10) == AskResult(value=True)
    assert store.query_internal(ASK) == AskResult(value=False)


def test_ping_is_one_ask_round_trip(fake):
    fake.replies = [Reply(body=b'{"head": {}, "boolean": true}')]
    assert _store(fake).ping() is True
    assert len(fake.requests) == 1
    assert "ASK" in urllib.parse.parse_qs(fake.requests[0].body.decode())["query"][0]


def test_redirect_not_followed(fake):
    fake.replies = [Reply(status=302, location="http://127.0.0.1:1/elsewhere")]
    with pytest.raises(StoreUnavailable):
        _store(fake).query(SELECT, max_rows=10)
    assert len(fake.requests) == 1


def test_redirect_target_receives_no_request(fake):
    target = FakeFuseki().start()
    try:
        target.replies = [Reply(body=b'{"head": {}, "boolean": true}')]
        fake.replies = [Reply(status=302, location=f"{target.base_url}/sparql")]
        with pytest.raises(StoreUnavailable) as info:
            _store(fake).query(SELECT, max_rows=10)
        assert info.value.reason == "bad_status"
        assert len(fake.requests) == 1
        assert target.requests == []
    finally:
        target.stop()


def test_oversized_response_refused(fake, monkeypatch):
    monkeypatch.setattr(fuseki_module, "MAX_RESPONSE_BYTES", 1000)
    fake.replies = [Reply(body=b" " * 5000 + b'{"head": {}, "boolean": true}')]
    with pytest.raises(StoreUnavailable) as info:
        _store(fake).query(ASK, max_rows=10)
    assert info.value.reason == "response_too_large"


def test_hanging_server_times_out(fake):
    fake.replies = [Reply(body=b'{"head": {}, "boolean": true}', delay_s=2)]
    store = _store(fake, query_s=0.2, load_s=0.2, health_s=0.2)
    started = time.monotonic()
    with pytest.raises(StoreUnavailable) as info:
        store.query(ASK, max_rows=10)
    assert info.value.reason == "timeout"
    assert time.monotonic() - started < 1.5
    with pytest.raises(StoreUnavailable):
        store.replace_graph(GRAPH, b"")
    with pytest.raises(StoreUnavailable):
        store.ping()


def test_unreachable_raises_store_unavailable():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    store = FusekiStore(f"http://127.0.0.1:{port}/ds", 1, 1, 1)
    with pytest.raises(StoreUnavailable) as info:
        store.query(ASK, max_rows=10)
    assert info.value.reason == "unreachable"
    with pytest.raises(StoreUnavailable):
        store.ping()


def test_error_message_has_no_body_text(fake):
    secret = b"SECRET-BODY-TEXT-zone-name"
    fake.replies = [Reply(status=500, body=secret), Reply(status=200, body=secret)]
    store = _store(fake)
    for call in (lambda: store.query(SELECT, max_rows=10), lambda: store.query_internal(SELECT)):
        with pytest.raises(StoreUnavailable) as info:
            call()
        assert "SECRET" not in str(info.value) and "SECRET" not in repr(info.value.__cause__)
        assert info.value.__suppress_context__ is True


def test_query_internal_timeout_override(fake):
    fake.replies = [Reply(body=_results([]), delay_s=2)]
    store = _store(fake, query_s=10)
    started = time.monotonic()
    with pytest.raises(StoreUnavailable) as info:
        store.query_internal(SELECT, timeout_s=0.2)
    assert info.value.reason == "timeout"
    assert time.monotonic() - started < 1.5
