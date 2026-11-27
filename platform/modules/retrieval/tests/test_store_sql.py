"""SQL store of the retrieval module on a migrated temporary database; synthetic chunks only."""
import logging

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.pool import NullPool

from kernel import migrations
from kernel.config import get_settings
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.retrieval.adapters import sql
from modules.retrieval.adapters.sql import (
    ChunkRecord, ModelConflict, SqlStore, StoreFailure, TablesMissing, chunks, default_engine, make_engine,
)

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

REF = ("fake.bow", "bow-v1", 3)
OTHER_NAME = ("fake.bow", "bow-v2", 3)
MARKER = "zq-marker-7431"


def rec(doc="d1", idx=0, vec=(1.0, 0.0, 0.0), *, collection="c", title="", excerpt="alpha beta", ref=REF,
        source="src", level="public", metadata=None, citation=None):
    return ChunkRecord(
        collection=collection, document_id=doc, chunk_index=idx, source=source, title=title, level=level,
        citation=citation or {}, metadata=metadata or {}, excerpt=excerpt, embedding=tuple(vec),
        model_id=ref[0], model_name=ref[1], dimensions=len(vec),
    )


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def store(engine):
    return SqlStore(engine)


def put(store, records, collection="c", ref=REF, ids=None):
    ids = ids if ids is not None else sorted({r.document_id for r in records})
    return store.replace(collection, ids, records, ref)


def rows(engine, sql="SELECT document_id, chunk_index FROM retrieval.chunks ORDER BY 1, 2", **p):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(sql), p)]


def search_vec(store, vec, *, collection="c", ref=REF, filters=None, limit=20):
    with store.snapshot(collection) as snap:
        return snap.vector_candidates(vec, ref, filters, limit)


def search_text(store, query, *, collection="c", ref=REF, filters=None, limit=20):
    with store.snapshot(collection) as snap:
        return snap.text_candidates(query, ref, filters, limit)


def test_table_matches_migration(engine):
    migrated = {
        r[0]: (r[1], r[2]) for r in rows(
            engine,
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull FROM pg_attribute a "
            "WHERE a.attrelid = 'retrieval.chunks'::regclass AND a.attnum > 0 AND NOT a.attisdropped",
        )
    }
    declared = {
        c.name: (c.type.compile(dialect=postgresql.dialect()).replace("public.", "").lower(),
                 not c.nullable if c.computed is None else False)
        for c in chunks.columns
    }
    assert set(declared) == set(migrated)
    for name, (ctype, notnull) in declared.items():
        assert migrated[name][0] == ctype, name
        if name != "tsv":
            assert migrated[name][1] == notnull, name
    assert migrated["tsv"][1] is False


def test_vector_round_trip(store, engine):
    put(store, [rec(vec=(0.5, 0.25, -1.0))])
    assert rows(engine, "SELECT vector_dims(embedding), dimensions FROM retrieval.chunks") == [(3, 3)]
    [cand] = search_vec(store, (0.5, 0.25, -1.0), limit=5)
    assert cand.value == pytest.approx(0.0, abs=1e-9)
    with store.snapshot("c") as snap:
        got = snap.fetch([("d1", 0)], REF, None)[("d1", 0)]
    assert got.embedding == (0.5, 0.25, -1.0)


def raw_insert(engine, **over):
    values = {"c": "c", "d": "d1", "i": 0, "src": "s", "lvl": "public", "e": "[1,2,3]", "dim": 3}
    values.update(over)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO retrieval.chunks (collection, document_id, chunk_index, source, title, level, excerpt, "
            "embedding, model_id, model_name, dimensions) VALUES (:c, :d, :i, :src, '', :lvl, 'x', "
            "CAST(:e AS public.vector), 'm', 'n', :dim)"), values)


def test_dimension_check_rejects_mismatch(engine):
    with pytest.raises(IntegrityError):
        raw_insert(engine, dim=4)


def test_level_check_rejects_personal(engine):
    with pytest.raises(IntegrityError):
        raw_insert(engine, lvl="personal")


@pytest.mark.parametrize("source", ["", "   "])
def test_blank_source_rejected_by_check(engine, source):
    with pytest.raises(IntegrityError):
        raw_insert(engine, src=source)


def test_replace_deletes_previous_chunks(store, engine):
    assert put(store, [rec("d1", 0), rec("d1", 1), rec("d2", 0)]) == (0, 3)
    assert put(store, [rec("d1", 0, excerpt="new")], ids=["d1"]) == (2, 1)
    assert rows(engine) == [("d1", 0), ("d2", 0)]
    assert rows(engine, "SELECT excerpt FROM retrieval.chunks WHERE document_id = 'd1'") == [("new",)]


def test_model_conflict_rolls_back(store, engine):
    put(store, [rec("d1", 0), rec("d2", 0)])
    before = rows(engine)
    with pytest.raises(ModelConflict):
        put(store, [rec("d1", 0, ref=OTHER_NAME)], ref=OTHER_NAME, ids=["d1"])
    assert rows(engine) == before
    assert rows(engine, "SELECT DISTINCT model_name FROM retrieval.chunks") == [("bow-v1",)]


def test_replace_of_every_document_allows_new_model(store, engine):
    put(store, [rec("d1", 0), rec("d2", 0)])
    put(store, [rec("d1", 0, ref=OTHER_NAME), rec("d2", 0, ref=OTHER_NAME)], ref=OTHER_NAME)
    assert rows(engine, "SELECT DISTINCT model_name FROM retrieval.chunks") == [("bow-v2",)]


def test_delete_returns_removed_chunks(store, engine):
    put(store, [rec("d1", 0), rec("d1", 1), rec("d2", 0)])
    assert store.delete("c", ["d1", "missing"]) == 2
    assert store.delete("c", []) == 0
    assert rows(engine) == [("d2", 0)]


def test_profile_reports_levels_refs_and_count(store):
    assert store.profile("c").chunks == 0
    put(store, [rec("d1", 0), rec("d2", 0, level="confidential")])
    p = store.profile("c")
    assert (p.levels, p.refs, p.chunks) == (frozenset({"public", "confidential"}), frozenset({REF}), 2)


def test_vector_candidates_order_and_tie_break(store):
    put(store, [
        rec("b", 0, (1, 0, 0)), rec("a", 1, (1, 0, 0)), rec("a", 0, (1, 0, 0)),
        rec("far", 0, (0, 1, 0)), rec("mid", 0, (1, 1, 0)),
    ])
    got = search_vec(store, (1, 0, 0))
    assert [(c.document_id, c.chunk_index) for c in got] == [
        ("a", 0), ("a", 1), ("b", 0), ("mid", 0), ("far", 0)]
    assert [c.value for c in got] == sorted(c.value for c in got)
    assert [(c.document_id) for c in search_vec(store, (1, 0, 0), limit=2)] == ["a", "a"]


def test_non_finite_vector_refused_without_value(store):
    with pytest.raises(ValueError) as e:
        search_vec(store, (1.0, float("nan"), 0.0))
    assert "nan" not in str(e.value).lower().replace("non-finite", "")
    with pytest.raises(ValueError):
        put(store, [rec(vec=(float("inf"), 0.0, 0.0))])


def test_text_candidates_rank_and_tie_break(store):
    put(store, [
        rec("b", 0, excerpt="penalty penalty penalty rule"), rec("a", 0, excerpt="penalty rule"),
        rec("c", 0, excerpt="penalty rule"), rec("z", 0, excerpt="unrelated words"),
    ])
    got = search_text(store, "penalty")
    ids = [c.document_id for c in got]
    assert "z" not in ids and sorted(ids) == ["a", "b", "c"]
    assert [c.value for c in got] == sorted((c.value for c in got), reverse=True)
    tied = [c.document_id for c in got if c.value == got[-1].value]
    assert tied == sorted(tied)
    assert search_text(store, "penalty rule") == search_text(store, "rule penalty")


@pytest.mark.parametrize("query", ["'", "\\", ":", "&", "|", "!", "(", ")", "*", "12345", "?!", "", "it's a | b & !c",
                                   "a\\'b", "(((", "x:*"])
def test_text_query_special_characters_do_not_raise(store, query):
    put(store, [rec("d1", 0, excerpt="it's a b c 12345 x")])
    assert isinstance(search_text(store, query), list)
    if query in ("?!", "", "'", "\\"):
        assert search_text(store, query) == []


def test_text_query_matches_word_with_quote_and_backslash(store):
    put(store, [rec("d1", 0, excerpt="the l'article applies"), rec("d2", 0, excerpt="nothing")])
    assert [c.document_id for c in search_text(store, "l'article")] == ["d1"]


def test_arabic_full_text_match(store):
    put(store, [rec("ar", 0, excerpt="الصفقات العمومية والعقوبات المالية"), rec("fr", 0, excerpt="marches publics")])
    assert [c.document_id for c in search_text(store, "المالية")] == ["ar"]
    assert [c.document_id for c in search_text(store, "marches")] == ["fr"]


def test_title_is_searchable(store):
    put(store, [rec("d1", 0, title="Article cinquante", excerpt="body")])
    assert [c.document_id for c in search_text(store, "cinquante")] == ["d1"]


def test_filters_exact_match(store):
    put(store, [
        rec("d1", 0, excerpt="alpha", metadata={"kind": "decree", "year": 2014}),
        rec("d2", 0, excerpt="alpha", metadata={"kind": "guide", "year": 2014}),
        rec("d3", 0, excerpt="alpha", metadata={"kind": "decree", "year": "2014"}),
    ])
    ids = lambda cands: sorted(c.document_id for c in cands)  # noqa: E731
    assert ids(search_text(store, "alpha", filters={"kind": "decree"})) == ["d1", "d3"]
    assert ids(search_text(store, "alpha", filters={"kind": "decree", "year": 2014})) == ["d1"]
    assert ids(search_vec(store, (1, 0, 0), filters={"kind": "guide"})) == ["d2"]
    assert search_vec(store, (1, 0, 0), filters={"kind": "Decree"}) == []
    assert len(search_vec(store, (1, 0, 0), filters={})) == 3


def test_candidates_and_fetch_ignore_other_reference_rows(store, engine):
    put(store, [rec("d1", 0)])
    with engine.begin() as conn:  # a stale row of the same id under another name, inserted directly
        conn.execute(text(
            "INSERT INTO retrieval.chunks (collection, document_id, chunk_index, source, title, level, "
            "excerpt, embedding, model_id, model_name, dimensions) VALUES ('c', 'old', 0, 's', '', 'public', "
            "'alpha beta', CAST('[1,0,0]' AS public.vector), 'fake.bow', 'bow-v2', 3)"))
    assert [c.document_id for c in search_vec(store, (1, 0, 0))] == ["d1"]
    assert [c.document_id for c in search_text(store, "alpha")] == ["d1"]
    with store.snapshot("c") as snap:
        assert set(snap.fetch([("d1", 0), ("old", 0)], REF, None)) == {("d1", 0)}
        assert set(snap.fetch([("old", 0)], OTHER_NAME, None)) == {("old", 0)}
        assert snap.fetch([("d1", 0)], ("fake.bow", "bow-v1", 4), None) == {}


def test_fetch_reapplies_filters(store):
    put(store, [rec("d1", 0, metadata={"k": "a"}), rec("d2", 0, metadata={"k": "b"})])
    with store.snapshot("c") as snap:
        assert set(snap.fetch([("d1", 0), ("d2", 0), ("d3", 0)], REF, {"k": "a"})) == {("d1", 0)}
        assert snap.fetch([], REF, None) == {}


def test_fetch_returns_verbatim_fields(store):
    put(store, [rec("d1", 2, source="decree 2014", title="T", citation={"article": "50", "v": 1, "ok": True, "n": None},
                    excerpt="exact text  \n with spaces")])
    with store.snapshot("c") as snap:
        got = snap.fetch([("d1", 2)], REF, None)[("d1", 2)]
    assert (got.source, got.title, got.excerpt, got.level) == ("decree 2014", "T", "exact text  \n with spaces", "public")
    assert got.citation == {"article": "50", "v": 1, "ok": True, "n": None}


def test_collections_are_isolated(store, engine):
    put(store, [rec("d1", 0, collection="c1")], collection="c1")
    put(store, [rec("d1", 0, collection="c2", excerpt="other")], collection="c2")
    assert [c.document_id for c in search_vec(store, (1, 0, 0), collection="c1")] == ["d1"]
    assert search_text(store, "other", collection="c1") == []
    assert store.delete("c1", ["d1"]) == 1
    assert rows(engine, "SELECT collection FROM retrieval.chunks") == [("c2",)]
    put(store, [rec("d1", 0, collection="c3", ref=OTHER_NAME)], collection="c3", ref=OTHER_NAME)  # own model


def test_snapshot_is_read_only_repeatable_read(store):
    put(store, [rec()])
    with store.snapshot("c") as snap:
        conn = snap._conn
        assert conn.execute(text("SHOW transaction_isolation")).scalar() == "repeatable read"
        assert conn.execute(text("SHOW transaction_read_only")).scalar() == "on"
        with pytest.raises(DBAPIError):
            conn.execute(text("DELETE FROM retrieval.chunks"))


def test_snapshot_ignores_commit_between_candidates_and_fetch(store):
    put(store, [rec("d1", 0, excerpt="alpha old")])

    def hook():
        put(store, [rec("d1", 0, excerpt="changed", ref=OTHER_NAME)], ref=OTHER_NAME, ids=["d1"])

    with store.snapshot("c", after_candidates=hook) as snap:
        cands = snap.text_candidates("alpha", REF, None, 20)
        got = snap.fetch([(c.document_id, c.chunk_index) for c in cands], REF, None)
    assert [r.excerpt for r in got.values()] == ["alpha old"]
    assert store.profile("c").refs == frozenset({OTHER_NAME})  # the commit did happen
    with store.snapshot("c") as snap:
        assert snap.fetch([("d1", 0)], REF, None) == {}


def test_missing_table_raises_tables_missing():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            store = SqlStore(eng)
            with pytest.raises(TablesMissing) as e:
                store.profile("c")
            assert (e.value.operation, e.value.error_class) == ("profile", "UndefinedTable")
            with pytest.raises(TablesMissing):
                put(store, [rec()])
            with pytest.raises(TablesMissing):
                search_vec(store, (1, 0, 0))
            with pytest.raises(StoreFailure):
                store.delete("c", ["d1"])
        finally:
            eng.dispose()


def assert_clean(exc, *markers):
    assert exc.__cause__ is None and exc.__context__ is None
    shown = " ".join([str(exc), repr(exc), *map(str, exc.args)])
    for m in markers:
        assert m not in shown


def test_sql_error_carries_no_parameter(store):
    with pytest.raises(StoreFailure) as e:
        put(store, [rec(excerpt=f"{MARKER}\x00tail")])
    assert_clean(e.value, MARKER)
    assert e.value.operation == "replace"
    assert not isinstance(e.value, TablesMissing)


def test_unicode_encode_error_carries_no_marker_or_cause(store):
    with pytest.raises(StoreFailure) as e:
        put(store, [rec(source=f"{MARKER}\ud800")])
    assert_clean(e.value, MARKER)
    assert e.value.error_class == "UnicodeEncodeError"


def test_sql_parameters_never_logged(engine, caplog):
    url = engine.url.render_as_string(hide_password=False)
    caplog.set_level(logging.INFO, logger="sqlalchemy.engine")

    def work(eng):
        s = SqlStore(eng)
        put(s, [rec(excerpt=f"{MARKER} alpha")])
        with s.snapshot("c") as snap:
            snap.text_candidates(MARKER, REF, None, 5)
            snap.vector_candidates((1, 0, 0), REF, {"k": MARKER}, 5)

    hidden = make_engine(url)
    try:
        work(hidden)
    finally:
        hidden.dispose()
    assert caplog.records and MARKER not in caplog.text
    caplog.clear()
    control = create_engine(url, poolclass=NullPool, echo=None)
    try:
        s = SqlStore(control)
        s.delete("c", [MARKER])
        with s.snapshot("c") as snap:
            snap.text_candidates(MARKER, REF, None, 5)
    finally:
        control.dispose()
    assert MARKER in caplog.text


def test_default_engine_hides_parameters_and_follows_configured_url():
    assert default_engine().hide_parameters is True
    before = get_settings().database_url
    with temporary_database() as url, configured_database(url):
        eng = default_engine()
        assert eng.hide_parameters is True
        assert eng.url.database == make_engine(url).url.database
        assert default_engine() is eng
    assert get_settings().database_url == before
    assert sql.default_engine().url.database == make_engine(before).url.database
