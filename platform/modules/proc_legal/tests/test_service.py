"""proc_legal service on invented, fictitious text: memory store, MemoryIndex or recording fake indexes."""
import ast
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pytest

import modules.proc_legal
from modules.proc_legal import service
from modules.proc_legal.adapters.memory import MemoryCorpusStore
from modules.proc_legal.contract import (
    LegalSource,
    SearchUnavailable,
    SourceArticle,
    VersionConflict,
)
from modules.proc_legal.search_index import MemoryIndex
from modules.proc_legal.sources import load_source_file
from modules.proc_legal.types import IndexHit

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> LegalSource:
    return load_source_file(FIXTURES / name)[0]


class RecordingIndex(MemoryIndex):
    def __init__(self):
        super().__init__()
        self.index_calls = 0
        self.search_calls: list[tuple] = []

    def index(self, entries):
        self.index_calls += 1
        return super().index(entries)

    def search(self, query, k, language, text_id, current_only):
        self.search_calls.append((k, language, text_id, current_only))
        return super().search(query, k, language, text_id, current_only)


class FailingIndex(RecordingIndex):
    def index(self, entries):
        self.index_calls += 1
        raise RuntimeError("boom")


class ScriptedIndex:
    """Returns the hits a test scripts, one list per call, and records the k asked."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.asked: list[int] = []

    def index(self, entries):
        return "memory"

    def search(self, query, k, language, text_id, current_only):
        self.asked.append(k)
        return self.responses.pop(0)


class SpyIndex(ScriptedIndex):
    """ScriptedIndex that also keeps every full call (k, language, text_id, current_only)."""

    def __init__(self, *responses):
        super().__init__(*responses)
        self.calls: list[tuple] = []

    def search(self, query, k, language, text_id, current_only):
        self.calls.append((k, language, text_id, current_only))
        return super().search(query, k, language, text_id, current_only)


@pytest.fixture
def store():
    return MemoryCorpusStore()


@pytest.fixture
def ix():
    return RecordingIndex()


def put(store, ix, name):
    return service.import_source(load(name), 0, store=store, index=ix)


def versions_source(version: str, effective: date, language="fr", text_id="fictif-multi", rank="decree",
                    label="legal", text="Phrase inventée (texte fictif) : le blorptan est imaginaire.",
                    articles=None):
    return LegalSource(
        text_id=text_id, title="Texte fictif multi", rank=rank, label=label, version=version,
        effective_date=effective, language=language, fictitious=True,
        articles=articles or [SourceArticle(key="1", heading="Article 1", text=text)])


def hit(article, version="v1", language="fr", text_id="fictif-decret-achats", excerpt=None):
    return IndexHit(text_id=text_id, version=version, language=language, key=article.key,
                    excerpt=article.text if excerpt is None else excerpt, score=1.0)


def stored(store, key, version="v1", language="fr", text_id="fictif-decret-achats"):
    return store.version_articles(text_id, version, language)[
        [a.key for a in store.version_articles(text_id, version, language)].index(key)]


# ---- import ----
def test_reimport_same_version_is_unchanged(store, ix):
    first = put(store, ix, "fictif_decret_v1_fr.yaml")
    assert first.status == "imported" and first.indexed and first.articles == 4
    calls = ix.index_calls
    before = store.state("fictif-decret-achats")
    second = put(store, ix, "fictif_decret_v1_fr.yaml")
    assert second.status == "unchanged" and second.indexed
    assert store.state("fictif-decret-achats") == before
    assert ix.index_calls == calls


def test_changed_text_under_same_version_is_refused(store, ix):
    put(store, ix, "fictif_decret_v1_fr.yaml")
    before = store.version_articles("fictif-decret-achats", "v1", "fr")
    src = load("fictif_decret_v1_fr.yaml")
    changed = src.model_copy(update={"articles": [
        SourceArticle(key=a.key, heading=a.heading, text=a.text + ("." if a.key == "2" else ""))
        for a in src.articles]})
    with pytest.raises(VersionConflict) as e:
        service.import_source(changed, store=store, index=ix)
    assert e.value.reason == "content_differs"
    assert store.version_articles("fictif-decret-achats", "v1", "fr") == before


def test_second_language_with_different_version_fields_refused(store, ix):
    put(store, ix, "fictif_decret_v1_fr.yaml")
    other = load("fictif_decret_v1_ar.yaml").model_copy(update={"effective_date": date(2018, 8, 2)})
    with pytest.raises(VersionConflict) as e:
        service.import_source(other, store=store, index=ix)
    assert e.value.reason == "version_fields_differ"
    assert "ar" not in store.state("fictif-decret-achats").versions["v1"].languages


def test_rank_change_refused(store, ix):
    service.import_source(versions_source("v1", date(2020, 1, 1)), store=store, index=ix)
    with pytest.raises(VersionConflict) as e:
        service.import_source(versions_source("v2", date(2021, 1, 1), rank="order"), store=store, index=ix)
    assert e.value.reason == "rank_differs"


def test_effective_date_taken_refused(store, ix):
    service.import_source(versions_source("v1", date(2020, 1, 1)), store=store, index=ix)
    with pytest.raises(VersionConflict) as e:
        service.import_source(versions_source("v2", date(2020, 1, 1)), store=store, index=ix)
    assert e.value.reason == "effective_date_taken"
    assert set(store.state("fictif-multi").versions) == {"v1"}


def test_import_reports_preamble_chars(store, ix):
    src, preamble = load_source_file(FIXTURES / "fictif_decret_v1_ar.yaml")
    assert service.import_source(src, preamble, store=store, index=ix).preamble_chars == preamble > 0


# ---- lookup ----
def load_decree(store, ix):
    for name in ("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml", "fictif_decret_v2_fr.yaml"):
        put(store, ix, name)


@pytest.fixture
def decree(store, ix, monkeypatch):
    load_decree(store, ix)
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "index", lambda: ix)
    return store


def test_lookup_returns_both_languages(store, ix, monkeypatch):
    for name in ("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml"):
        put(store, ix, name)
    monkeypatch.setattr(service, "store", lambda: store)
    found = service.get_article("fictif-decret-achats", "50", version="v1")
    assert found.version == "v1" and found.article == "50" and found.missing_languages == []
    assert found.fr.text == stored(store, "50").text
    assert found.ar.text == stored(store, "50", language="ar").text
    assert found.ar.language == "ar" and found.fr.heading == "Article 50"


def test_missing_language_is_reported_not_translated(decree):
    found = service.get_article("fictif-decret-achats", "50")  # v2: French only
    assert found.version == "v2"
    assert found.ar is None and found.missing_languages == ["ar"]
    assert "cinq jours" in found.fr.text


def test_lookup_latest_by_default(decree):
    assert service.get_article("fictif-decret-achats", "1").version == "v2"


def test_lookup_explicit_version(decree):
    found = service.get_article("fictif-decret-achats", "50", version="v1")
    assert found.version == "v1" and "trois jours" in found.fr.text
    assert found.ar is not None


def test_version_in_force_at_date_boundaries(decree):
    at = lambda d: service.get_article("fictif-decret-achats", "50", at=d)  # noqa: E731
    assert at(date(2019, 12, 31)).version == "v1"
    assert at(date(2020, 1, 1)).version == "v2"
    assert at(date(2018, 8, 1)).version == "v1"
    assert at(date(2018, 7, 31)) is None


def test_version_and_at_together_is_value_error(decree):
    with pytest.raises(ValueError):
        service.get_article("fictif-decret-achats", "50", version="v1", at=date(2019, 1, 1))


def test_lookup_accepts_any_key_spelling(decree):
    assert service.get_article("fictif-decret-achats", "٥٠", version="v1").article == "50"
    assert service.get_article("fictif-decret-achats", "Art. 50", version="v1").article == "50"
    assert service.get_article("fictif-decret-achats", "Article 50bis", version="v1").article == "50 bis"


def test_unknown_text_version_or_article_is_none(decree):
    assert service.get_article("fictif-inconnu", "1") is None
    assert service.get_article("fictif-decret-achats", "1", version="v9") is None
    assert service.get_article("fictif-decret-achats", "99") is None
    assert service.get_article("fictif-decret-achats", "pas une clé") is None


# ---- search: verification, coverage, versions ----
def test_search_drops_hit_not_matching_stored_article(store):
    ix = RecordingIndex()
    put(store, ix, "fictif_decret_v1_fr.yaml")
    art1, art2 = stored(store, "1"), stored(store, "2")
    ghost = IndexHit("fictif-decret-achats", "v1", "fr", "99", art1.text, 1.0)
    scripted = ScriptedIndex([
        hit(art1, excerpt="le zorbilon est une phrase altérée"),  # tampered excerpt
        hit(art1, version="v9"),                                   # version that is not stored
        ghost,                                                     # article that does not exist
        hit(art2),                                                 # the only honest hit
    ])
    found = service.search("zorbilon", 5, store=store, index=scripted)
    assert [(h.article, h.version) for h in found] == [("2", "v1")]
    assert found[0].excerpt == art2.text and found[0].fictitious is True
    assert found[0].label == "legal" and found[0].rank == "decree"
    assert found[0].effective_date == date(2018, 8, 1) and found[0].heading == "Article 2"


def test_search_empty_corpus_makes_no_index_call(store, ix):
    assert service.search("zorbilon", 5, store=store, index=ix) == []
    assert ix.search_calls == []
    put(store, ix, "fictif_decret_v1_fr.yaml")
    assert service.search("zorbilon", 5, text_id="fictif-inconnu", store=store, index=ix) == []
    assert service.search("زوربيلون", 5, language="ar", store=store, index=ix) == []  # never imported in Arabic
    assert ix.search_calls == []


def test_search_defaults_to_latest_version(store, ix):
    load_decree(store, ix)
    fr = service.search("quindolep", 5, language="fr", store=store, index=ix)
    assert [(h.version, h.article) for h in fr] == [("v2", "50")]
    ar = service.search("كويندولب", 5, language="ar", store=store, index=ix)
    assert [(h.version, h.language) for h in ar] == [("v1", "ar")]
    both = service.search("quindolep", 5, language="fr", all_versions=True, store=store, index=ix)
    assert {h.version for h in both} == {"v1", "v2"}
    assert ix.search_calls[0][3] is True and ix.search_calls[-1][3] is False  # filtered inside the query


def test_search_dedupes_and_caps_at_k(store):
    ix = RecordingIndex()
    put(store, ix, "fictif_decret_v1_fr.yaml")
    arts = store.version_articles("fictif-decret-achats", "v1", "fr")
    scripted = ScriptedIndex([hit(arts[0]), hit(arts[0]), hit(arts[1]), hit(arts[2]), hit(arts[3])])
    found = service.search("x", 3, store=store, index=scripted)
    assert [h.article for h in found] == ["1", "2", "50"]
    assert scripted.asked == [12]


def test_search_refetches_with_max_k_when_short(store):
    ix = RecordingIndex()
    put(store, ix, "fictif_decret_v1_fr.yaml")
    arts = store.version_articles("fictif-decret-achats", "v1", "fr")
    junk = [hit(arts[0], excerpt="altéré")] * 7
    scripted = ScriptedIndex(junk + [hit(arts[0])], [hit(arts[0]), hit(arts[1])])
    found = service.search("x", 2, store=store, index=scripted)
    assert scripted.asked == [8, 50] and len(found) == 2
    # fewer hits than asked: nothing more to fetch
    scripted = ScriptedIndex([hit(arts[0], excerpt="altéré"), hit(arts[1])])
    found = service.search("x", 2, store=store, index=scripted)
    assert scripted.asked == [8] and [h.article for h in found] == ["2"]
    # enough survivors: no second call
    scripted = ScriptedIndex([hit(arts[0])] * 6 + [hit(arts[1])] * 2)
    service.search("x", 2, store=store, index=scripted)
    assert scripted.asked == [8]


def test_search_unindexed_covered_version_raises(store):
    broken = FailingIndex()
    report = service.import_source(load("fictif_decret_v1_fr.yaml"), store=store, index=broken)
    assert report.indexed is False
    working = RecordingIndex()
    service.import_source(load("fictif_guide_fr.yaml"), store=store, index=working)
    with pytest.raises(SearchUnavailable) as e:
        service.search("zorbilon", 5, store=store, index=working)
    assert e.value.error_class == "index_incomplete"
    with pytest.raises(SearchUnavailable):
        service.search("zorbilon", 5, text_id="fictif-decret-achats", store=store, index=working)
    assert working.search_calls == []
    found = service.search("mirlotane", 5, text_id="fictif-guide-achats", store=store, index=working)
    assert [h.article for h in found] == ["1"]
    assert found[0].label == "recommendation" and found[0].rank == "guide"


def test_search_current_version_not_crowded_out(store):
    ix = MemoryIndex()
    for n in range(1, 6):
        service.import_source(versions_source(f"v{n}", date(2020 + n, 1, 1)), store=store, index=ix)
    found = service.search("blorptan", 1, store=store, index=ix)
    assert [h.version for h in found] == ["v5"]


def two_identical_versions(store):
    """v1 and v2 hold the same text, so only the coverage set can tell their hits apart."""
    ix = MemoryIndex()
    service.import_source(versions_source("v1", date(2020, 1, 1)), store=store, index=ix)
    service.import_source(versions_source("v2", date(2021, 1, 1)), store=store, index=ix)
    return store.version_articles("fictif-multi", "v1", "fr")[0]


def test_current_not_crowded_out_service_asks_index_for_current_only(store):
    two_identical_versions(store)
    scripted = SpyIndex([], [])
    service.search("blorptan", 1, store=store, index=scripted)
    service.search("blorptan", 1, all_versions=True, store=store, index=scripted)
    assert [call[3] for call in scripted.calls] == [True, False]


def test_current_not_crowded_out_coverage_set_alone_drops_older_version_hit(store):
    art = two_identical_versions(store)
    # an index that ignores current_only and ranks the older version first
    scripted = SpyIndex([hit(art, "v1", text_id="fictif-multi"), hit(art, "v2", text_id="fictif-multi")])
    found = service.search("blorptan", 5, store=store, index=scripted)
    assert [h.version for h in found] == ["v2"]
    both = service.search("blorptan", 5, all_versions=True, store=store, index=SpyIndex(
        [hit(art, "v1", text_id="fictif-multi"), hit(art, "v2", text_id="fictif-multi")]))
    assert [h.version for h in both] == ["v1", "v2"]


def test_current_not_crowded_out_refetch_at_max_k_alone_finds_the_current_hit(store):
    art = two_identical_versions(store)
    older = [hit(art, "v1", text_id="fictif-multi")] * 4  # fills the first page of k=1: 4 * 1 hits
    scripted = SpyIndex(older, [hit(art, "v2", text_id="fictif-multi")])
    found = service.search("blorptan", 1, store=store, index=scripted)
    assert [h.version for h in found] == ["v2"]
    assert [call[0] for call in scripted.calls] == [4, service.MAX_K]


class LockSpyStore(MemoryCorpusStore):
    def __init__(self, log):
        super().__init__()
        self.log = log

    @contextmanager
    def index_lock(self, text_id):
        with super().index_lock(text_id):
            self.log.append("lock")
            try:
                yield
            finally:
                self.log.append("unlock")

    def state(self, text_id):
        self.log.append("state")
        return super().state(text_id)

    def mark_indexed(self, *args):
        self.log.append("mark")
        return super().mark_indexed(*args)


class LogIndex(MemoryIndex):
    def __init__(self, log, fail=False):
        super().__init__()
        self.log, self.fail = log, fail

    def index(self, entries):
        self.log.append("index")
        if self.fail:
            raise SearchUnavailable("ConnectError")
        return super().index(entries)


def test_sync_index_reads_state_and_indexes_inside_the_lock():
    log: list[str] = []
    st = LockSpyStore(log)
    service.import_source(versions_source("v1", date(2020, 1, 1)), store=st, index=MemoryIndex())
    log.clear()
    service.sync_index("fictif-multi", "fr", store=st, index=LogIndex(log))
    assert log == ["lock", "state", "index", "mark", "unlock"]


def test_sync_index_releases_the_lock_when_the_index_fails():
    log: list[str] = []
    st = LockSpyStore(log)
    service.import_source(versions_source("v1", date(2020, 1, 1)), store=st, index=MemoryIndex())
    log.clear()
    with pytest.raises(SearchUnavailable):
        service.sync_index("fictif-multi", "fr", store=st, index=LogIndex(log, fail=True))
    assert log == ["lock", "state", "index", "unlock"]
    service.sync_index("fictif-multi", "fr", store=st, index=MemoryIndex())  # the lock is free again


def test_blank_only_version_marked_indexed_without_index_call(store, ix):
    src = versions_source("v1", date(2020, 1, 1), articles=[
        SourceArticle(key="1", heading="Article 1 (abrogé)", text="")])
    report = service.import_source(src, store=store, index=ix)
    assert report.indexed is True and report.index_error is None
    assert store.state("fictif-multi").versions["v1"].languages["fr"].indexed_at is not None
    assert ix._docs == {}
    assert service.search("quoi", 5, store=store, index=ix) == []


def test_sync_rebuild_flips_current(store, ix):
    put(store, ix, "fictif_decret_v1_fr.yaml")
    put(store, ix, "fictif_decret_v1_ar.yaml")
    assert {m.current for a, m in ix._docs.values() if a.language == "fr"} == {True}
    put(store, ix, "fictif_decret_v2_fr.yaml")
    fr = {a.version: m.current for a, m in ix._docs.values() if a.language == "fr"}
    assert fr == {"v1": False, "v2": True}
    assert {m.current for a, m in ix._docs.values() if a.language == "ar"} == {True}


def test_backfill_keeps_current_on_newer_version(store, ix):
    service.import_source(versions_source("v2", date(2022, 1, 1)), store=store, index=ix)
    service.import_source(versions_source("v1", date(2020, 1, 1), text="Phrase fictive plus ancienne."),
                          store=store, index=ix)
    current = {a.version: m.current for a, m in ix._docs.values()}
    assert current == {"v1": False, "v2": True}


def test_unchanged_reimport_retries_unindexed(store):
    first = service.import_source(load("fictif_decret_v1_fr.yaml"), store=store, index=FailingIndex())
    assert first.status == "imported" and first.indexed is False
    ix = RecordingIndex()
    second = service.import_source(load("fictif_decret_v1_fr.yaml"), store=store, index=ix)
    assert second.status == "unchanged" and second.indexed is True and second.index_error is None
    assert ix.index_calls == 1


def test_index_failure_keeps_version_and_retry_indexes(store, monkeypatch):
    first = service.import_source(load("fictif_decret_v1_fr.yaml"), store=store, index=FailingIndex())
    assert first.status == "imported" and first.indexed is False and first.index_error == "RuntimeError"
    assert "boom" not in first.model_dump_json()
    monkeypatch.setattr(service, "store", lambda: store)
    assert service.get_article("fictif-decret-achats", "1").fr.text == stored(store, "1").text  # still readable
    assert service.list_texts()[0].versions[0].languages["fr"].indexed is False
    ix = RecordingIndex()
    second = service.import_source(load("fictif_decret_v1_fr.yaml"), store=store, index=ix)
    assert second.indexed is True
    assert service.list_texts()[0].versions[0].languages["fr"].indexed is True


def test_index_unavailable_class_is_reported(store):
    class Down(RecordingIndex):
        def index(self, entries):
            raise SearchUnavailable("ConnectError")
    report = service.import_source(load("fictif_decret_v1_fr.yaml"), store=store, index=Down())
    assert report.indexed is False and report.index_error == "SearchUnavailable"


# ---- fictitious, listing ----
def test_fictitious_flag_carried_everywhere(store, ix, monkeypatch):
    load_decree(store, ix)
    monkeypatch.setattr(service, "store", lambda: store)
    assert service.get_article("fictif-decret-achats", "1").fictitious is True
    assert all(h.fictitious for h in service.search("zorbilon", 5, store=store, index=ix))
    texts = service.list_texts()
    assert texts and all(v.fictitious for t in texts for v in t.versions)
    real = versions_source("r1", date(2021, 1, 1), text_id="reel-test").model_copy(update={"fictitious": False})
    service.import_source(real, store=store, index=ix)
    flags = {v.version: v.fictitious for t in service.list_texts() for v in t.versions}
    assert flags["r1"] is False and flags["v1"] is True
    assert service.get_article("reel-test", "1").fictitious is False


def test_list_texts_orders_versions_and_counts(store, ix, monkeypatch):
    load_decree(store, ix)
    monkeypatch.setattr(service, "store", lambda: store)
    [text] = service.list_texts()
    assert [v.version for v in text.versions] == ["v1", "v2"]
    assert text.versions[0].languages["fr"].articles == 4 and text.versions[1].languages.keys() == {"fr"}
    assert text.rank == "decree" and text.versions[0].published == date(2018, 7, 15)


# ---- health ----
def test_health_reports_empty_corpus(store, monkeypatch):
    monkeypatch.setattr(service, "store", lambda: store)
    h = service.health()
    assert h.status == "ok" and h.db_schema == "proc_legal"
    assert h.details["corpus"] == "empty"
    assert h.details["texts"] == h.details["versions"] == h.details["articles"] == 0


def test_health_down_reports_class_only(monkeypatch):
    class Broken(MemoryCorpusStore):
        def ping(self):
            raise ConnectionError("postgresql://user:secret@host/db")
    monkeypatch.setattr(service, "store", lambda: Broken())
    h = service.health()
    assert h.status == "down" and h.details["error"] == "ConnectionError"
    assert "secret" not in h.model_dump_json()


def test_health_counts_after_import(store, ix, monkeypatch):
    monkeypatch.setattr(service, "store", lambda: store)
    put(store, ix, "fictif_decret_v1_fr.yaml")
    put(store, ix, "fictif_decret_v1_ar.yaml")
    d = service.health().details
    assert (d["texts"], d["versions"], d["articles"], d["unindexed"]) == (1, 1, 8, 0)
    assert d["fictitious_versions"] == 1 and d["corpus"] == "fictitious_only"
    service.import_source(versions_source("r1", date(2021, 1, 1), text_id="reel-test")
                          .model_copy(update={"fictitious": False}), store=store, index=ix)
    assert service.health().details["corpus"] == "loaded"
    service.import_source(load("fictif_guide_fr.yaml"), store=store, index=FailingIndex())
    assert service.health().details["unindexed"] == 1


# ---- selection ----
def test_memory_setting_selects_memory_singletons():
    service._reset_memory()
    assert isinstance(service.store(), MemoryCorpusStore) and service.store() is service.store()
    assert isinstance(service.index(), MemoryIndex) and service.index() is service.index()
    first = service.store()
    service._reset_memory()
    assert service.store() is not first
    service._reset_memory()


def test_default_path_uses_memory_store_and_index():
    service._reset_memory()
    try:
        report = service.import_source(load("fictif_guide_fr.yaml"))
        assert report.indexed is True
        assert [h.article for h in service.search("mirlotane", 3)] == ["1"]
        assert service.get_article("fictif-guide-achats", "3.2").fr.heading == "Section 3.2"
    finally:
        service._reset_memory()


# ---- no generation ----
BANNED_NAMES = {"generate", "stream", "decide"}
IMPORT_CALLS = {"import_module", "__import__"}


def _names_inference(dotted: str) -> bool:
    return "inference" in dotted.split(".")


def generation_findings(source: str) -> list[str]:
    """Everything in `source` that imports the inference module or defines or calls generate, stream or decide."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [f"import {a.name}" for a in node.names if _names_inference(a.name)]
        elif isinstance(node, ast.ImportFrom):
            if _names_inference(node.module or ""):
                found.append(f"from {node.module} import ...")
            found += [f"from {node.module or '.'} import {a.name}" for a in node.names
                      if a.name == "inference" or a.name in BANNED_NAMES]
        elif isinstance(node, ast.Call):
            callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            args = [*node.args, *(k.value for k in node.keywords)]
            if callee in IMPORT_CALLS:
                found += [f"{callee}({a.value!r})" for a in args
                          if isinstance(a, ast.Constant) and isinstance(a.value, str) and "inference" in a.value]
            if callee in BANNED_NAMES:
                found.append(f"call {callee}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in BANNED_NAMES:
                found.append(f"def {node.name}")
        elif isinstance(node, ast.Attribute) and node.attr in BANNED_NAMES:
            found.append(f"attribute {node.attr}")
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            found.append(f"name {node.id}")
    return found


def test_proc_legal_never_calls_generation():
    root = Path(modules.proc_legal.__file__).parent
    files = [p for p in root.rglob("*.py") if "tests" not in p.relative_to(root).parts]
    assert {p.name for p in files} >= {"service.py", "search_index.py", "store.py", "sql.py", "memory.py"}
    for path in files:
        assert generation_findings(path.read_text(encoding="utf-8")) == [], path


@pytest.mark.parametrize("bad", [
    "def generate():\n    pass\n",
    "async def stream():\n    pass\n",
    "class decide:\n    pass\n",
    "from modules import inference\n",
    "from modules.inference import contract\n",
    "from modules.inference.contract import generate as g\n",
    "from . import inference\n",
    "import modules.inference\n",
    "import modules.inference.contract as llm\n",
    "import importlib\nimportlib.import_module('modules.inference.contract')\n",
    "from importlib import import_module\nimport_module('modules.inference')\n",
    "__import__('modules.inference')\n",
    "x.generate('q')\n",
    "stream(1)\n",
    "model.decide()\n",
])
def test_generation_checker_catches_every_form(bad):
    assert generation_findings(bad), bad


@pytest.mark.parametrize("good", [
    "from modules.retrieval import contract as retrieval\nimport importlib\nimportlib.import_module('modules.retrieval')\n",
    "from modules.proc_legal import service\ninferred = 1\nstreams = []\n",
])
def test_generation_checker_accepts_clean_code(good):
    assert generation_findings(good) == []
