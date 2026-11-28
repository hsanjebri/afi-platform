"""Legal routes answer 503 with a fixed body when the store fails: no DSN, SQL, driver text or class name leaks."""
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import ArgumentError, OperationalError, ProgrammingError

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_legal import contract, service
from modules.proc_legal.adapters import sql
from modules.proc_legal.adapters.sql import SqlCorpusStore

FIXTURES = Path(contract.__file__).parent / "tests" / "fixtures"
DECREE = "fictif-decret-achats"
DSN = "postgresql://afi:fake-secret@db.example:5432/afi"
STATEMENT = "SELECT * FROM proc_legal.texts"
CORPUS_DOWN = "Corpus juridique indisponible."
SEARCH_DOWN = "Recherche juridique indisponible."
ROUTES = [
    pytest.param("/legal/texts", {}, CORPUS_DOWN, id="texts"),
    pytest.param(f"/legal/texts/{DECREE}/articles/50", {}, CORPUS_DOWN, id="article"),
    pytest.param("/legal/search", {"q": "quindolep"}, SEARCH_DOWN, id="search"),
]


@pytest.fixture(autouse=True)
def memory_corpus():
    service._reset_memory()
    yield
    service._reset_memory()


@pytest.fixture
def client(monkeypatch):
    return signed_in_client(app, monkeypatch, ["procurement_officer"])[0]


class FakeEngine:
    def __init__(self, err: Exception):
        self.err = err

    def connect(self):
        raise self.err

    def begin(self):
        raise self.err


def operational():
    return OperationalError(STATEMENT, {"p": "x"}, Exception(f"could not connect to {DSN}"))


def argument():
    return ArgumentError(f"Could not parse URL {DSN}")


def os_error():
    return OSError(f"cannot reach {DSN}")


def undefined_table():
    return ProgrammingError(STATEMENT, {}, psycopg.errors.UndefinedTable('relation "proc_legal.texts" does not exist'))


@pytest.mark.parametrize("url,params,detail", ROUTES)
@pytest.mark.parametrize("make_error", [operational, argument, os_error])
def test_routes_503_without_detail(client, monkeypatch, url, params, detail, make_error):
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore(engine=FakeEngine(make_error())))
    r = client.get(url, params=params)
    assert r.status_code == 503 and r.json() == {"detail": detail}
    for leak in ("fake-secret", "db.example", "postgresql", "SELECT", "OperationalError", "ArgumentError"):
        assert leak not in r.text


@pytest.mark.parametrize("url,params,detail", ROUTES)
def test_routes_503_on_malformed_database_port(client, monkeypatch, url, params, detail):
    monkeypatch.setattr(sql, "get_engine", lambda: create_engine("postgresql+psycopg://u:p@h:not-a-port/db"))
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore())
    r = client.get(url, params=params)
    assert r.status_code == 503 and r.json() == {"detail": detail}
    for leak in ("not-a-port", "u:p@h", "ValueError"):
        assert leak not in r.text


@pytest.mark.parametrize("url,params,detail", ROUTES)
def test_routes_503_when_schema_missing(client, monkeypatch, url, params, detail):
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore(engine=FakeEngine(undefined_table())))
    r = client.get(url, params=params)
    assert r.status_code == 503 and r.json() == {"detail": detail}
    for leak in ("proc_legal.texts", "UndefinedTable", "StoreNotMigrated"):
        assert leak not in r.text


def test_routes_unchanged_when_store_works(client):
    source, preamble = contract.load_source_file(FIXTURES / "fictif_decret_v1_fr.yaml")
    contract.import_source(source, preamble)
    assert client.get("/legal/texts").status_code == 200
    assert client.get(f"/legal/texts/{DECREE}/articles/50", params={"version": "v1"}).status_code == 200
