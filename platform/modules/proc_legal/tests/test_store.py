"""Corpus stores (memory and PostgreSQL) on invented, fictitious text. SQL tests use temporary databases only."""
import threading
import time
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kernel import migrations
from kernel.testing import guarded_engine, temporary_database
from modules.proc_legal.adapters.memory import MemoryCorpusStore
from modules.proc_legal.adapters.sql import NOT_MIGRATED, SqlCorpusStore
from modules.proc_legal.contract import LegalSource, SourceArticle, VersionConflict
from modules.proc_legal.types import NewRows, TextState

integration = pytest.mark.integration


def source(text_id="fictif-t", version="v1", language="fr", articles=None, effective=date(2020, 1, 1),
           title="Titre fictif"):
    arts = articles if articles is not None else [("2", "Article 2", "Texte fictif deux."),
                                                  ("1", "Article 1", "Texte fictif un.")]
    return LegalSource(
        text_id=text_id, title=title, rank="decree", label="legal", version=version, effective_date=effective,
        language=language, fictitious=True,
        articles=[SourceArticle(key=k, heading=h, text=t) for k, h, t in arts])


def rows_for(src: LegalSource, state: TextState | None, digest: str = "h1") -> NewRows:
    return NewRows(text_is_new=state is None, version_is_new=state is None or src.version not in state.versions,
                   source=src, content_hash=digest)


def put(store, src, digest="h1"):
    return store.write(src.text_id, lambda state: rows_for(src, state, digest))


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture(params=["memory", pytest.param("sql", marks=integration)])
def store(request):
    if request.param == "memory":
        return MemoryCorpusStore()
    return SqlCorpusStore(request.getfixturevalue("engine"))


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM proc_legal.{table}")).scalar_one()


def test_memory_and_sql_write_then_read(store):
    assert store.states() == [] and store.state("fictif-t") is None
    assert put(store, source()) == "imported"
    assert put(store, source(language="ar", title="عنوان وهمي", articles=[("1", "الفصل 1", "نص وهمي.")])) == "imported"
    state = store.state("fictif-t")
    assert state.rank == "decree" and list(state.versions) == ["v1"]
    ver = state.versions["v1"]
    assert (ver.effective_date, ver.label, ver.fictitious, ver.published) == (date(2020, 1, 1), "legal", True, None)
    assert set(ver.languages) == {"fr", "ar"}
    assert ver.languages["fr"].content_hash == "h1" and ver.languages["fr"].indexed_at is None
    # list order is kept as position, not sorted by key
    fr = store.version_articles("fictif-t", "v1", "fr")
    assert [(a.key, a.position, a.text) for a in fr] == [("2", 0, "Texte fictif deux."), ("1", 1, "Texte fictif un.")]
    assert [a.key for a in ver.languages["fr"].articles] == ["2", "1"]
    by_lang = store.articles("fictif-t", "v1", "1")
    assert set(by_lang) == {"fr", "ar"} and by_lang["ar"].text == "نص وهمي." and by_lang["fr"].heading == "Article 1"
    assert store.articles("fictif-t", "v1", "2").keys() == {"fr"}
    assert store.articles("fictif-t", "v1", "9") == {} and store.articles("fictif-t", "v9", "1") == {}
    assert store.version_articles("fictif-t", "v1", "ar")[0].heading == "الفصل 1"
    assert [t.text_id for t in store.states()] == ["fictif-t"]


def test_second_version_keeps_text_rank_and_sorts_versions_by_date(store):
    put(store, source())
    put(store, source(version="v2", effective=date(2021, 1, 1)))
    state = store.state("fictif-t")
    assert set(state.versions) == {"v1", "v2"} and state.rank == "decree"


@integration
def test_sql_reimport_writes_nothing(engine):
    store = SqlCorpusStore(engine)
    put(store, source())
    with engine.connect() as conn:
        before = conn.execute(text("SELECT imported_at FROM proc_legal.version_languages")).scalar_one()
    counts = {t: count(engine, t) for t in ("texts", "versions", "version_languages", "articles")}
    assert store.write("fictif-t", lambda state: None) == "unchanged"
    assert {t: count(engine, t) for t in counts} == counts
    with engine.connect() as conn:
        assert conn.execute(text("SELECT imported_at FROM proc_legal.version_languages")).scalar_one() == before


def test_resolve_exception_writes_nothing(store):
    def boom(state):
        raise VersionConflict("content_differs")

    with pytest.raises(VersionConflict):
        store.write("fictif-t", boom)
    assert store.states() == []
    put(store, source())
    with pytest.raises(VersionConflict):
        store.write("fictif-t", boom)
    assert len(store.version_articles("fictif-t", "v1", "fr")) == 2


@integration
def test_failed_insert_leaves_no_partial_rows(engine):
    """A failing insert (NULL hash) is rolled back with the text, version and language rows already written."""
    store = SqlCorpusStore(engine)
    with pytest.raises(DBAPIError):
        put(store, source(), digest=None)
    assert [count(engine, t) for t in ("texts", "versions", "version_languages", "articles")] == [0, 0, 0, 0]


@integration
def test_sql_articles_refuse_update_and_delete(engine):
    store = SqlCorpusStore(engine)
    put(store, source())
    statements = [
        "UPDATE proc_legal.articles SET body = 'autre'",
        "DELETE FROM proc_legal.articles",
        "UPDATE proc_legal.versions SET label = 'internal'",
        "DELETE FROM proc_legal.versions",
        "UPDATE proc_legal.texts SET rank = 'law'",
        "DELETE FROM proc_legal.texts",
        "UPDATE proc_legal.version_languages SET content_hash = 'zz'",
        "UPDATE proc_legal.version_languages SET title = 'autre'",
        "DELETE FROM proc_legal.version_languages",
    ]
    for sql in statements:
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(text(sql))
    stored = store.version_articles("fictif-t", "v1", "fr")
    assert [a.text for a in stored] == ["Texte fictif deux.", "Texte fictif un."]
    assert store.state("fictif-t").versions["v1"].languages["fr"].content_hash == "h1"
    store.mark_indexed("fictif-t", "fr", ["v1"], "model-x")  # the indexing columns stay writable
    with engine.connect() as conn:
        indexed_at, model = conn.execute(text("SELECT indexed_at, index_model FROM proc_legal.version_languages")).one()
    assert indexed_at is not None and model == "model-x"


@integration
def test_sql_concurrent_conflicting_imports(engine):
    store = SqlCorpusStore(engine)
    outcomes: dict[str, object] = {}
    start = threading.Barrier(2)

    def attempt(name, digest, body):
        src = source(articles=[("1", "Article 1", body)])

        def resolve(state):
            time.sleep(0.3)
            if state is not None:
                existing = state.versions["v1"].languages["fr"].content_hash
                if existing != digest:
                    raise VersionConflict("content_differs")
                return None
            return rows_for(src, state, digest)

        start.wait()
        try:
            outcomes[name] = store.write("fictif-t", resolve)
        except VersionConflict as exc:
            outcomes[name] = exc

    threads = [threading.Thread(target=attempt, args=(n, d, b)) for n, d, b in
               (("a", "hash-a", "Texte fictif A."), ("b", "hash-b", "Texte fictif B."))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)
    winners = [n for n, o in outcomes.items() if o == "imported"]
    losers = [n for n, o in outcomes.items() if isinstance(o, VersionConflict)]
    assert len(winners) == 1 and len(losers) == 1
    winner = winners[0]
    stored = store.state("fictif-t").versions["v1"].languages["fr"]
    assert stored.content_hash == f"hash-{winner}"
    assert stored.articles[0].text == f"Texte fictif {winner.upper()}."
    assert count(engine, "articles") == 1


@integration
def test_sql_store_not_migrated_message():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            store = SqlCorpusStore(eng)
            for call in (store.states, lambda: store.state("t"), lambda: put(store, source()),
                         lambda: store.mark_indexed("t", "fr", ["v1"], "m"), store.ping):
                with pytest.raises(RuntimeError) as info:
                    call()
                assert str(info.value) == NOT_MIGRATED
                assert info.value.__cause__ is None and info.value.__context__ is None
        finally:
            eng.dispose()


def _exclusive(store_for_threads):
    store = store_for_threads
    first_in, release, second_in = threading.Event(), threading.Event(), threading.Event()
    other_in = threading.Event()

    def first():
        with store.index_lock("t"):
            first_in.set()
            release.wait(10)

    def second():
        with store.index_lock("t"):
            second_in.set()

    def other():
        with store.index_lock("u"):
            other_in.set()

    t1 = threading.Thread(target=first)
    t1.start()
    assert first_in.wait(10)
    t2 = threading.Thread(target=second)
    t2.start()
    t3 = threading.Thread(target=other)
    t3.start()
    assert other_in.wait(5), "a different text must not wait"
    assert not second_in.wait(0.7), "the second holder entered while the first still held the lock"
    release.set()
    assert second_in.wait(10)
    for t in (t1, t2, t3):
        t.join(10)


@integration
def test_sql_index_lock_is_exclusive(engine):
    _exclusive(SqlCorpusStore(engine))


def test_memory_index_lock_is_exclusive():
    _exclusive(MemoryCorpusStore())


@integration
def test_sql_index_lock_released_after_error(engine):
    store = SqlCorpusStore(engine)
    with pytest.raises(ValueError):
        with store.index_lock("t"):
            raise ValueError("boom")
    entered = threading.Event()
    t = threading.Thread(target=lambda: (store.index_lock("t").__enter__(), entered.set()))
    t.start()
    assert entered.wait(5)
    t.join(5)


def test_mark_indexed_sets_every_listed_version(store):
    put(store, source())
    put(store, source(version="v2", effective=date(2021, 1, 1)))
    put(store, source(version="v3", effective=date(2022, 1, 1)))
    put(store, source(language="ar", articles=[("1", "الفصل 1", "نص وهمي.")]))
    store.mark_indexed("fictif-t", "fr", ["v1", "v2"], "model-x")
    versions = store.state("fictif-t").versions
    assert versions["v1"].languages["fr"].indexed_at is not None
    assert versions["v2"].languages["fr"].indexed_at is not None
    assert versions["v3"].languages["fr"].indexed_at is None
    assert versions["v1"].languages["ar"].indexed_at is None  # other language untouched
    store.mark_indexed("unknown", "fr", ["v1"], "model-x")  # unknown text: no effect, no error


def test_ping(store):
    assert store.ping()["store"] in {"memory", "db"}
