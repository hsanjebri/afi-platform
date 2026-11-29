"""The knowledge export over a database filled by the synthetic import: what is read, what is never read, what leaves."""
import ast
import re
from pathlib import Path

import pytest
from sqlalchemy import event, text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_data import adapters, contract, service
from modules.dalila_data.adapters.knowledge import KnowledgeSchemaSource
from modules.dalila_data.contract import KnowledgeEntry, KnowledgeExport
from modules.dalila_data.knowledge_edit_store import MemoryEditStore
from modules.dalila_data.knowledge_review import load_review
from modules.dalila_data.synthetic import SENTINEL
from modules.dalila_data.tests.knowledge_helpers import real_redactor, review

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

ADAPTER_FILE = Path(adapters.__file__).with_name("knowledge.py")
LINK_COLUMNS = {"source_log_id", "created_by", "nb_utilisations"}
LINK_FIELDS = LINK_COLUMNS | {"session_id", "promoteur_id", "promoter"}


@pytest.fixture(scope="module")
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            contract.load_synthetic(eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def statements(engine):
    seen: list[str] = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    yield seen
    event.remove(engine, "before_cursor_execute", capture)


def _export(engine, reviewed):
    return service.list_knowledge_redacted(adapter=KnowledgeSchemaSource(engine), review=reviewed,
                                           redact=real_redactor(None), edits=MemoryEditStore())


def _first_row_sha(engine) -> str:
    """The hash of row 1 as the export computes it: read from the pending listing, never typed in."""
    from modules.dalila_data.knowledge import classify
    source = KnowledgeSchemaSource(engine)
    result = classify(source.rows(), known_names=source.known_names(), review=review(ruling=False),
                      redact=real_redactor(None))
    return next(p.content_sha256 for p in result.pending if p.id == 1)


def test_export_from_synthetic_import(engine):
    closed = service.list_knowledge_redacted(adapter=KnowledgeSchemaSource(engine), review=load_review(),
                                             redact=real_redactor(None), edits=MemoryEditStore())
    assert closed.entries == []  # the committed file ships closed: row 1 is active but not reviewed
    assert closed.held == {"pending_review": 1, "inactive": 1}
    assert closed.import_run_id is not None

    opened = _export(engine, review((1, _first_row_sha(engine))))
    assert [e.id for e in opened.entries] == [1]
    assert opened.held == {"inactive": 1}  # row 2 is inactive
    assert opened.entries[0].level == "confidential"


def test_adapter_never_selects_link_columns(engine, statements):
    tree = ast.parse(ADAPTER_FILE.read_text())
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body
                  and isinstance(n.body[0], ast.Expr)}  # prose may name the columns it never reads
    literals = "\n".join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                         and isinstance(n.value, str) and id(n) not in docstrings)
    for banned in (*LINK_COLUMNS, "chatbot_logs"):
        assert not re.search(rf"\b{banned}\b", literals), banned
    _export(engine, review(ruling=False))
    tables = {m for sql in statements for m in re.findall(r"dalila_data\.(\w+)", sql)}
    assert tables == {"chatbot_knowledge", "lot_holders", "import_runs"}
    for sql in statements:
        assert not any(re.search(rf"\b{column}\b", sql) for column in LINK_COLUMNS)


def test_no_link_field_in_models():
    assert not set(KnowledgeEntry.model_fields) & LINK_FIELDS
    assert not set(KnowledgeExport.model_fields) & LINK_FIELDS


def test_known_promoter_name_redacted_from_synthetic_row(engine):
    promoter = KnowledgeSchemaSource(engine).known_names()[0]
    assert promoter  # the synthetic lot holders carry one
    with engine.begin() as conn:
        conn.execute(text("UPDATE dalila_data.chatbot_knowledge SET reponse = :t, question = :t, mots_cles = :t "
                          "WHERE id = 1"), {"t": f"Voir le dossier de {promoter} demain"})
    try:
        source = KnowledgeSchemaSource(engine)
        from modules.dalila_data.knowledge import classify
        from modules.guards import contract as guards
        result = classify(source.rows(), known_names=source.known_names(), review=review(ruling=False),
                          redact=guards.redact_personal_data)
        pending = next(p for p in result.pending if p.id == 1)
        for field in (pending.question, pending.answer, pending.keywords):
            assert promoter not in field and "[NAME]" in field
        assert pending.removed == {"name": 3}
    finally:
        contract.load_synthetic(engine)  # back to the synthetic set for the other tests


def test_unmigrated_schema_raises_runtime_error():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            source = KnowledgeSchemaSource(eng)
            for read in (source.rows, source.known_names, source.last_import_run_id):
                with pytest.raises(RuntimeError, match="not migrated"):
                    read()
        finally:
            eng.dispose()


def test_synthetic_text_is_the_sentinel(engine):
    """The synthetic rows hold the sentinel, so the export holds it only inside redacted, reviewed text."""
    rows = KnowledgeSchemaSource(engine).rows()
    assert [r.id for r in rows] == [1, 2] and [r.active for r in rows] == [True, False]
    assert all(SENTINEL in r.question for r in rows)
