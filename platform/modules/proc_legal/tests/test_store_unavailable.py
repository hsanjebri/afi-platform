"""Store failures become CorpusUnavailable with a class name only. No database: a fake engine raises the errors."""
from contextlib import contextmanager

import psycopg
import psycopg.errors
import pytest
import sqlalchemy
from sqlalchemy.exc import ArgumentError, OperationalError, ProgrammingError

from modules.proc_legal import service
from modules.proc_legal.adapters import sql
from modules.proc_legal.adapters.sql import SqlCorpusStore, _guard
from modules.proc_legal.contract import CorpusUnavailable, SearchUnavailable, VersionConflict

FAKE_DSN = "postgresql://afi:fake-secret@db.example:5432/afi"
FAKE_DSN_MESSAGE = f"connection to {FAKE_DSN} failed"
LEAKS = ("fake-secret", "db.example", "postgresql", "SELECT")


class FakeEngine:
    def __init__(self, err):
        self.err = err

    def begin(self):
        raise self.err

    def connect(self):
        raise self.err


def _calls(store):
    return {
        "states": store.states,
        "state": lambda: store.state("t"),
        "articles": lambda: store.articles("t", "v1", "1"),
        "version_articles": lambda: store.version_articles("t", "v1", "fr"),
        "write": lambda: store.write("t", lambda state: None),
        "mark_indexed": lambda: store.mark_indexed("t", "fr", ["v1"], "m"),
        "ping": store.ping,
        "index_lock": lambda: _enter_lock(store),
    }


def _enter_lock(store):
    with store.index_lock("t"):
        pass


METHODS = list(_calls(SqlCorpusStore(engine=FakeEngine(None))))
ERRORS = [
    lambda: OperationalError("SELECT * FROM proc_legal.texts", {}, Exception(FAKE_DSN_MESSAGE)),
    lambda: psycopg.OperationalError(FAKE_DSN_MESSAGE),
    lambda: ConnectionRefusedError(FAKE_DSN_MESSAGE),
]


def _assert_clean(e: CorpusUnavailable, name: str):
    assert e.error_class == name
    for leak in LEAKS:
        assert leak not in str(e) and leak not in repr(e)
    assert e.__cause__ is None and e.__context__ is None


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("make", ERRORS)
def test_sql_store_failure_becomes_corpus_unavailable(make, method):
    err = make()
    store = SqlCorpusStore(engine=FakeEngine(err))
    with pytest.raises(CorpusUnavailable) as info:
        _calls(store)[method]()
    _assert_clean(info.value, type(err).__name__)


@pytest.mark.parametrize("method", METHODS)
def test_engine_construction_error_is_wrapped(monkeypatch, method):
    def boom():
        raise ArgumentError(f"Could not parse SQLAlchemy URL from string '{FAKE_DSN}'")

    monkeypatch.setattr(sql, "get_engine", boom)
    with pytest.raises(CorpusUnavailable) as info:
        _calls(SqlCorpusStore())[method]()
    _assert_clean(info.value, "ArgumentError")


def test_malformed_database_port_is_corpus_unavailable(monkeypatch):
    monkeypatch.setattr(sql, "get_engine",
                        lambda: sqlalchemy.create_engine("postgresql+psycopg://u:p@h:not-a-port/db"))
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore())
    with pytest.raises(CorpusUnavailable) as info:
        service.list_texts()
    _assert_clean(info.value, "ValueError")
    with pytest.raises(SearchUnavailable) as info:
        service.search("q")
    assert isinstance(info.value, CorpusUnavailable)
    for leak in ("u:p@h", "not-a-port"):
        assert leak not in str(info.value) and leak not in repr(info.value)
    with pytest.raises(CorpusUnavailable) as info:
        service.get_article("t", "1")
    assert not isinstance(info.value, ValueError)
    _assert_clean(info.value, "ValueError")
    for leak in ("u:p@h", "not-a-port"):
        assert leak not in str(info.value)


def _missing_schema():
    return ProgrammingError("SELECT ...", {}, psycopg.errors.UndefinedTable('relation "proc_legal.texts" does not exist'))


@pytest.mark.parametrize("method", METHODS)
def test_missing_schema_is_corpus_unavailable(method):
    store = SqlCorpusStore(engine=FakeEngine(_missing_schema()))
    with pytest.raises(CorpusUnavailable) as info:
        _calls(store)[method]()
    _assert_clean(info.value, "StoreNotMigrated")
    assert "proc_legal.texts" not in str(info.value)


def test_missing_schema_health(monkeypatch):
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore(engine=FakeEngine(_missing_schema())))
    h = service.health()
    assert h.status == "down" and h.details["error"] == "StoreNotMigrated"


@pytest.mark.parametrize("err", [VersionConflict("content_differs"), ValueError("x")])
def test_guard_passes_resolver_errors_through(err):
    def boom():
        raise err

    with pytest.raises(type(err)) as info:
        _guard(boom)
    assert info.value is err


def _failing_service(monkeypatch):
    err = OperationalError("SELECT 1", {}, Exception(FAKE_DSN_MESSAGE))
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore(engine=FakeEngine(err)))


def test_service_reads_raise_corpus_unavailable(monkeypatch):
    _failing_service(monkeypatch)
    with pytest.raises(CorpusUnavailable):
        service.list_texts()
    with pytest.raises(CorpusUnavailable):
        service.get_article("t", "1")


def test_search_store_failure_is_search_unavailable(monkeypatch):
    _failing_service(monkeypatch)

    class NeverIndex:
        def search(self, *a, **k):
            raise AssertionError("index must not be called")

    monkeypatch.setattr(service, "index", lambda: NeverIndex())
    with pytest.raises(SearchUnavailable) as info:
        service.search("q")
    assert isinstance(info.value, CorpusUnavailable)
    assert info.value.error_class == "OperationalError"
    for leak in LEAKS:
        assert leak not in str(info.value)


def test_health_reports_store_failure_class(monkeypatch):
    _failing_service(monkeypatch)
    h = service.health()
    assert h.status == "down" and h.details["error"] == "OperationalError"
    for leak in LEAKS:
        assert leak not in repr(h.details)


def test_search_unavailable_message_unchanged():
    assert str(SearchUnavailable("X")) == "Recherche indisponible : X"
    assert str(CorpusUnavailable("X")) == "Corpus indisponible : X"
