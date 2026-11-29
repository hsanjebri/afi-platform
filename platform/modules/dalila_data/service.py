"""dalila_data service: picks the data source from DALILA_SOURCE and reports module health."""
from typing import TYPE_CHECKING

from sqlalchemy import text

from kernel.db import get_engine
from kernel.health import ModuleHealth
from modules.dalila_data.settings import get_dalila_settings

if TYPE_CHECKING:
    from modules.dalila_data.contract import DalilaSource, KnowledgeExport
    from modules.dalila_data.knowledge import Classification, Redactor
    from modules.dalila_data.knowledge_review import KnowledgeReview

SCHEMA = "dalila_data"


def _source_name() -> str:
    return get_dalila_settings().source


def source() -> "DalilaSource":
    name = _source_name()
    if name == "imported":
        from modules.dalila_data.adapters.imported import ImportedSchemaSource
        return ImportedSchemaSource()
    raise RuntimeError(f"unknown DALILA_SOURCE value {name!r}; only 'imported' is built")


def classify_knowledge(*, adapter=None, review: "KnowledgeReview | None" = None,
                       redact: "Redactor | None" = None, scheme: str | None = None) -> "Classification":
    """Wire the SQL reads, the committed review file and the guards redactor; one pass gives entries and pending rows."""
    from modules.dalila_data import knowledge
    from modules.dalila_data.adapters.knowledge import KnowledgeSchemaSource
    from modules.dalila_data.contract import KNOWLEDGE_REDACTION_SCHEME
    from modules.dalila_data.knowledge_review import load_review
    from modules.guards import contract as guards

    source_ = adapter or KnowledgeSchemaSource()
    return knowledge.classify(
        source_.rows(), known_names=source_.known_names(),
        review=review if review is not None else load_review(),
        redact=redact or guards.redact_personal_data,
        scheme=scheme or KNOWLEDGE_REDACTION_SCHEME,
    )


def list_knowledge_redacted(*, adapter=None, review: "KnowledgeReview | None" = None,
                            redact: "Redactor | None" = None,
                            scheme: str | None = None, edits=None) -> "KnowledgeExport":
    """The reviewed rows, redacted; an empty review file exports nothing. A person's latest edit not undone replaces
    the text of its entry (an edit by an authenticated human is the review of the overlay; see knowledge_edit)."""
    from modules.dalila_data import knowledge_edit
    from modules.dalila_data.adapters.knowledge import KnowledgeSchemaSource
    from modules.dalila_data.contract import KNOWLEDGE_REDACTION_SCHEME, KnowledgeExport
    from modules.dalila_data.knowledge_edit_store import store

    source_ = adapter or KnowledgeSchemaSource()
    result = classify_knowledge(adapter=source_, review=review, redact=redact, scheme=scheme)
    active = (edits if edits is not None else store()).active()
    entries, held = result.entries, result.held
    if active:
        entries, held = knowledge_edit.apply_overlay(
            result, source_.rows(), active, scheme=scheme or KNOWLEDGE_REDACTION_SCHEME)
    return KnowledgeExport(import_run_id=source_.last_import_run_id(), entries=entries, held=held)


def health() -> ModuleHealth:
    try:
        with get_engine().connect() as conn:
            runs = conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.import_runs")).scalar_one()
            zones = conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.zones")).scalar_one()
            lots = conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.lots")).scalar_one()
        return ModuleHealth(module="dalila_data", status="ok", db_schema=SCHEMA,
                            details={"imported": runs > 0, "zones": zones, "lots": lots})
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="dalila_data", status="down", db_schema=SCHEMA,
                            details={"error": type(e).__name__})
