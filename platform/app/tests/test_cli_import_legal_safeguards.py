"""`rassed import-legal`: operator recorded in the audit, refusals before import, store failures print the class only.

Only invented texts, memory stores (conftest forces them); the SQL store is faked, nothing connects."""
import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg.errors
import pytest
import sqlalchemy
import yaml
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.cli import main
from modules.audit import contract as audit
from modules.proc_legal import contract as legal
from modules.proc_legal import service
from modules.proc_legal.adapters import sql
from modules.proc_legal.adapters.sql import SqlCorpusStore

FIXTURES = Path(__file__).resolve().parents[2] / "modules" / "proc_legal" / "tests" / "fixtures"
V1_FR = str(FIXTURES / "fictif_decret_v1_fr.yaml")
FAKE_DSN = "postgresql://afi:fake-secret@db.example:5432/afi"
LEAKS = ("fake-secret", "db.example", "postgresql", "SELECT")


@pytest.fixture(autouse=True)
def fresh_memory():
    service._reset_memory()
    yield
    service._reset_memory()


class FakeEngine:
    def __init__(self, err):
        self.err = err

    def begin(self):
        raise self.err

    def connect(self):
        raise self.err


def entries():
    return audit.list_events(module="proc_legal")


def run(*args):
    return main(["import-legal", "--fictitious", *args])


def spy_import(monkeypatch):
    calls = []
    monkeypatch.setattr(legal, "import_source", lambda *a, **kw: calls.append(a) or None)
    return calls


def test_import_without_by_audits_as_system(capsys):
    assert run(V1_FR) == 0
    [e] = entries()
    assert (e.actor, e.actor_kind) == ("system", "system")


def test_import_by_records_operator(capsys):
    assert run(V1_FR, "--by", "operateur-test") == 0
    [e] = entries()
    assert (e.actor, e.actor_kind) == ("operateur-test", "user")


def test_second_run_writes_no_new_audit_entry(capsys):
    assert run(V1_FR) == 0
    assert run(V1_FR) == 0
    assert len(entries()) == 1


def test_cli_future_version_refused(monkeypatch, capsys):
    monkeypatch.setattr(service, "_now", lambda: datetime(2018, 7, 31, 10, 0, tzinfo=UTC))
    assert run(V1_FR) == 2
    out = capsys.readouterr()
    assert "Refusé : effective_date_in_future" in out.err
    assert out.out == ""
    assert service.list_texts() == []
    assert entries() == []


def test_cli_json_escaped_nul_refused_before_import(tmp_path, monkeypatch, capsys):
    bad = tmp_path / "nul.json"
    text = Path(V1_FR).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    data["title"] = "Décret\u0000fictif"
    data["published"] = str(data["published"])
    data["effective_date"] = str(data["effective_date"])
    bad.write_text(json.dumps(data), encoding="utf-8")
    calls = spy_import(monkeypatch)
    assert run(str(bad)) == 2
    assert "Refusé : unsupported_character" in capsys.readouterr().err
    assert calls == []
    assert entries() == []


def assert_clean(out, *forbidden):
    for leak in forbidden:
        assert leak not in out.out and leak not in out.err


def test_cli_store_failure_prints_type_only(monkeypatch, capsys):
    err = OperationalError("SELECT * FROM proc_legal.texts", {}, Exception(f"connection to {FAKE_DSN} failed"))
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore(engine=FakeEngine(err)))
    assert run(V1_FR) == 2
    out = capsys.readouterr()
    assert "Échec : CorpusUnavailable" in out.err
    assert_clean(out, *LEAKS)


def test_cli_malformed_database_port_prints_type_only(monkeypatch, capsys):
    monkeypatch.setattr(sql, "get_engine",
                        lambda: sqlalchemy.create_engine("postgresql+psycopg://u:p@h:not-a-port/db"))
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore())
    assert run(V1_FR) == 2
    out = capsys.readouterr()
    assert "Échec : CorpusUnavailable" in out.err
    assert_clean(out, "not-a-port", "u:p@h", "ValueError")


def test_cli_missing_schema_prints_type_only(monkeypatch, capsys):
    err = ProgrammingError("SELECT ...", {},
                           psycopg.errors.UndefinedTable('relation "proc_legal.texts" does not exist'))
    monkeypatch.setattr(service, "store", lambda: SqlCorpusStore(engine=FakeEngine(err)))
    assert run(V1_FR) == 2
    out = capsys.readouterr()
    assert "Échec : CorpusUnavailable" in out.err
    assert_clean(out, "proc_legal.texts", "UndefinedTable")


def test_cli_tagged_source_refused_before_import(tmp_path, monkeypatch, capsys):
    tagged = tmp_path / "tagged.yaml"
    tagged.write_text(Path(V1_FR).read_text(encoding="utf-8").replace(
        'title: "Décret fictif de test (texte fictif)"', "title: !!binary YQBi"), encoding="utf-8")
    calls = spy_import(monkeypatch)
    assert run(str(tagged)) == 2
    assert "Refusé : unsupported_value" in capsys.readouterr().err
    assert calls == []


def test_cli_audit_failure_keeps_text_and_rerun_completes(monkeypatch, capsys):
    real = audit.record

    def failing(event):
        raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")

    monkeypatch.setattr(audit, "record", failing)
    assert run(V1_FR) == 2
    err = capsys.readouterr().err
    assert "AuditWriteFailed" in err and "relancer la même commande" in err
    assert service.get_article("fictif-decret-achats", "1") is not None
    assert entries() == []
    monkeypatch.setattr(audit, "record", real)
    assert run(V1_FR) == 0
    assert '"status":"unchanged"' in capsys.readouterr().out
    assert len(entries()) == 1
