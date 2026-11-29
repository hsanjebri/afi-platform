"""dalila_semantic service: wires the default ports and delegates to the mapping, template, knowledge and sync steps."""
from kernel.health import ModuleHealth
from modules.dalila_semantic.contract import (
    SCHEMA, ConceptMapping, KnowledgeResult, KnowledgeSyncReport, SyncReport, ZoneSelection,
)
from modules.dalila_semantic.ports import KnowledgeSyncPorts, Ports, StateStore, StateUnavailable
from modules.language.contract import VarietyCode


def default_ports() -> Ports:
    """Ports whose callables look the contract function up at call time, so tests can monkeypatch it."""
    from modules.dalila_ontology import contract as ontology
    from modules.dalila_semantic.adapters.sql import SqlStateStore
    from modules.guards import contract as guards
    from modules.inference import contract as inference
    from modules.retrieval import contract as retrieval

    return Ports(
        version=lambda *a, **kw: ontology.version(*a, **kw),
        concepts=lambda *a, **kw: ontology.concepts(*a, **kw),
        match_label=lambda *a, **kw: ontology.match_label(*a, **kw),
        select=lambda *a, **kw: ontology.select(*a, **kw),
        search=lambda *a, **kw: retrieval.search(*a, **kw),
        index=lambda *a, **kw: retrieval.index(*a, **kw),
        delete_documents=lambda *a, **kw: retrieval.delete_documents(*a, **kw),
        decide=lambda *a, **kw: inference.decide(*a, **kw),
        redact=lambda text: guards.redact_personal_data(text).text,
        state=SqlStateStore(),
    )


def default_knowledge_ports() -> KnowledgeSyncPorts:
    """Knowledge sync ports with their own state table and lock; contract functions are looked up at call time."""
    from modules.dalila_data import contract as dalila_data
    from modules.dalila_semantic.adapters.sql import KNOWLEDGE_LOCK_KEY, SqlStateStore, knowledge_index
    from modules.guards import contract as guards
    from modules.retrieval import contract as retrieval

    return KnowledgeSyncPorts(
        export=lambda: dalila_data.list_knowledge_redacted(),
        index=lambda *a, **kw: retrieval.index(*a, **kw),
        delete_documents=lambda *a, **kw: retrieval.delete_documents(*a, **kw),
        redact=lambda text: guards.redact_personal_data(text).text,
        state=SqlStateStore(table=knowledge_index, lock_key=KNOWLEDGE_LOCK_KEY),
    )


def map_concepts(text: str, *, variety: VarietyCode | None = None, ports: Ports | None = None) -> ConceptMapping:
    from modules.dalila_semantic import mapping

    return mapping.map_concepts(text, variety=variety, ports=ports or default_ports())


def zones_for(features: list[str], *, ports: Ports | None = None) -> ZoneSelection:
    from modules.dalila_semantic import templates

    return templates.zones_for(features, ports=ports or default_ports())


def search_knowledge(question: str, *, k: int = 5, ports: Ports | None = None) -> KnowledgeResult:
    from modules.dalila_semantic import knowledge

    return knowledge.search_knowledge(question, k=k, ports=ports or default_ports())


def sync_concepts(*, force: bool = False, ports: Ports | None = None) -> SyncReport:
    from modules.dalila_semantic import sync

    return sync.sync_concepts(force=force, ports=ports or default_ports())


def sync_knowledge(*, force: bool = False, ports: KnowledgeSyncPorts | None = None) -> KnowledgeSyncReport:
    from modules.dalila_semantic import knowledge_sync

    return knowledge_sync.sync_knowledge(force=force, ports=ports or default_knowledge_ports())


def health(state: StateStore | None = None) -> ModuleHealth:
    """One bounded read of the state table; never raises."""
    try:
        if state is None:
            from modules.dalila_semantic.adapters.sql import SqlStateStore

            state = SqlStateStore()
        stored = state.read()
    except StateUnavailable:
        return ModuleHealth(module=SCHEMA, status="degraded", db_schema=SCHEMA, details={"error": "state_unavailable"})
    except Exception:  # any database or import error: degrade, never raise
        return ModuleHealth(module=SCHEMA, status="degraded", db_schema=SCHEMA, details={"error": "state_unavailable"})
    return ModuleHealth(module=SCHEMA, status="ok", db_schema=SCHEMA, details={
        "indexed_version": stored.version[:12] if stored else None,
        "documents": stored.documents if stored else 0})
