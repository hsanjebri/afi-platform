"""proc_legal search keeps the caller's data level: it reaches the retrieval port, and fakes without it still work."""
from pathlib import Path

import pytest

from modules.proc_legal import contract, search_index, service
from modules.proc_legal.adapters.memory import MemoryCorpusStore
from modules.proc_legal.search_index import MemoryIndex, RetrievalIndex
from modules.proc_legal.sources import load_source_file

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def recorder(monkeypatch):
    """A memory store holding one fictitious text, a RetrievalIndex as the service's index, and a recording port."""
    store = MemoryCorpusStore()
    service.import_source(load_source_file(FIXTURES / "fictif_decret_v1_fr.yaml")[0], 0, store=store,
                          index=MemoryIndex())
    calls: list[dict] = []

    def fake_search(query, collection, k=5, filters=None, level=None):
        calls.append({"level": level})
        return []

    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "index", lambda: RetrievalIndex())
    monkeypatch.setattr(search_index.retrieval, "search", fake_search)
    return calls


def test_contract_forwards_level(recorder):
    contract.search("une question", level="confidential")
    assert recorder and all(c["level"] == "confidential" for c in recorder)


def test_default_level_unchanged(recorder):
    contract.search("une question")
    assert recorder and all(c["level"] is None for c in recorder)


def test_existing_index_fakes_still_work(monkeypatch):
    store = MemoryCorpusStore()
    service.import_source(load_source_file(FIXTURES / "fictif_decret_v1_fr.yaml")[0], 0, store=store,
                          index=MemoryIndex())

    class OldIndex:
        def index(self, entries):
            return "memory"

        def search(self, query, k, language, text_id, current_only):
            return []

    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "index", lambda: OldIndex())
    assert contract.search("une question") == []
