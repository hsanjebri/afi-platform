"""Legal corpus over HTTP: exact lookup, cited search, error mapping and roles, on invented fictitious text."""
from pathlib import Path

import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_legal import contract, service
from modules.proc_legal.adapters.memory import MemoryCorpusStore
from modules.proc_legal.contract import SearchUnavailable

FIXTURES = Path(contract.__file__).parent / "tests" / "fixtures"
DECREE = "fictif-decret-achats"
ALL_FILES = ("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml", "fictif_decret_v2_fr.yaml",
             "fictif_guide_fr.yaml")


@pytest.fixture(autouse=True)
def memory_corpus():
    service._reset_memory()
    yield
    service._reset_memory()


def load(*names):
    for name in names:
        source, preamble = contract.load_source_file(FIXTURES / name)
        contract.import_source(source, preamble)


@pytest.fixture
def client(monkeypatch):
    load(*ALL_FILES)
    return signed_in_client(app, monkeypatch, ["procurement_officer"])[0]


class BrokenSearchIndex:
    def index(self, entries):
        return "memory"

    def search(self, query, k, language, text_id, current_only):
        raise SearchUnavailable("ConnectError")


class FailingIndexing:
    def index(self, entries):
        raise SearchUnavailable("ConnectError")

    def search(self, query, k, language, text_id, current_only):
        return []


def test_lookup_route_returns_both_languages(client):
    body = client.get(f"/legal/texts/{DECREE}/articles/50", params={"version": "v1"}).json()
    assert body["article"] == "50" and body["version"] == "v1" and body["fictitious"] is True
    assert "quindolep" in body["fr"]["text"] and "كويندولب" in body["ar"]["text"]
    assert body["missing_languages"] == []
    latest = client.get(f"/legal/texts/{DECREE}/articles/50").json()
    assert latest["version"] == "v2" and latest["ar"] is None and latest["missing_languages"] == ["ar"]
    assert client.get(f"/legal/texts/{DECREE}/articles/50", params={"at": "2019-06-01"}).json()["version"] == "v1"
    spaced = client.get(f"/legal/texts/{DECREE}/articles/50 BIS", params={"version": "v1"})
    assert spaced.status_code == 200 and spaced.json()["article"] == "50 bis"
    assert client.get("/legal/texts").json()[0]["text_id"] in {DECREE, "fictif-guide-achats"}


def test_lookup_route_404_and_422(client):
    base = f"/legal/texts/{DECREE}/articles"
    for url, params in ((f"{base}/999", {}), (f"{base}/1", {"version": "v9"}), ("/legal/texts/fictif-nope/articles/1", {}),
                        (f"{base}/1", {"at": "1900-01-01"})):
        r = client.get(url, params=params)
        assert (r.status_code, r.json()["detail"]) == (404, "Article introuvable."), url
    for url, params in ((f"{base}/abc", {}), (f"{base}/0", {}), (f"{base}/1", {"version": "v1", "at": "2019-01-01"}),
                        (f"{base}/1", {"at": "not-a-date"})):
        assert client.get(url, params=params).status_code == 422, url


def test_search_route_returns_cited_hits(client):
    hits = client.get("/legal/search", params={"q": "quindolep", "text_id": DECREE}).json()
    assert hits
    top = hits[0]
    assert (top["text_id"], top["article"]) == (DECREE, "50")
    assert top["fictitious"] is True and top["label"] == "legal" and top["rank"] == "decree"
    assert {"version", "language", "effective_date", "heading", "excerpt", "score"} <= set(top)
    ar = client.get("/legal/search", params={"q": "كويندولب", "language": "ar"}).json()
    assert ar and all(h["language"] == "ar" for h in ar)
    guide = client.get("/legal/search", params={"q": "mirlotane", "k": 1}).json()
    assert len(guide) == 1 and guide[0]["label"] == "recommendation"
    old = client.get("/legal/search", params={"q": "quindolep", "text_id": DECREE, "all_versions": "true"}).json()
    assert {h["version"] for h in old} == {"v1", "v2"}


def test_search_route_503_without_content(client, monkeypatch):
    monkeypatch.setattr(service, "index", lambda: BrokenSearchIndex())
    r = client.get("/legal/search", params={"q": "quindolep secret"})
    assert r.status_code == 503 and r.json() == {"detail": "Recherche juridique indisponible."}
    assert "quindolep" not in r.text and "ConnectError" not in r.text


def test_search_route_503_when_index_incomplete(monkeypatch):
    store = MemoryCorpusStore()
    for name in ("fictif_decret_v1_fr.yaml",):
        source, preamble = contract.load_source_file(FIXTURES / name)
        assert service.import_source(source, preamble, store=store, index=FailingIndexing()).indexed is False
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "index", lambda: BrokenSearchIndex())
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    r = client.get("/legal/search", params={"q": "quindolep"})
    assert r.status_code == 503 and r.json() == {"detail": "Recherche juridique indisponible."}
    assert "index_incomplete" not in r.text and "quindolep" not in r.text


def test_search_query_bounds(client):
    assert client.get("/legal/search", params={"q": ""}).status_code == 422
    assert client.get("/legal/search").status_code == 422
    assert client.get("/legal/search", params={"q": "x" * 2001}).status_code == 422
    assert client.get("/legal/search", params={"q": "x" * 2000}).status_code == 200
    assert client.get("/legal/search", params={"q": "x", "k": 0}).status_code == 422
    assert client.get("/legal/search", params={"q": "x", "k": 21}).status_code == 422
    assert client.get("/legal/search", params={"q": "x", "k": 20}).status_code == 200
    assert client.get("/legal/search", params={"q": "x", "k": 1}).status_code == 200
    assert client.get("/legal/search", params={"q": "x", "language": "de"}).status_code == 422
    rejected = client.get("/legal/search", params={"q": "secret" * 400})
    assert rejected.status_code == 422 and "secret" not in rejected.text


def test_legal_admin_reads_and_role_without_access_is_403(monkeypatch):
    load("fictif_decret_v1_fr.yaml")
    legal, _ = signed_in_client(app, monkeypatch, ["legal_admin"])
    assert legal.get("/legal/texts").status_code == 200
    assert legal.get(f"/legal/texts/{DECREE}/articles/1").status_code == 200
    assert legal.get("/legal/search", params={"q": "zorbilon"}).status_code == 200
    for roles in (["dalila_admin"], ["afi_agent"]):
        other, _ = signed_in_client(app, monkeypatch, roles)
        for url in ("/legal/texts", f"/legal/texts/{DECREE}/articles/1", "/legal/search?q=zorbilon"):
            assert other.get(url).status_code == 403, (roles, url)
