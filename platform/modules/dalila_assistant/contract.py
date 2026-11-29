"""dalila_assistant public contract: the free-text assistant of Dalila and its typed reply.

One turn: personal data removed, scope and route decided by code, one read-only tool, every figure, table and
citation written by code; the model words five routes only and is checked before sending. The memory holds codes
only. Implementations are imported lazily.
"""
from kernel.health import ModuleHealth
from modules.dalila_assistant.models import (
    MAX_EXCERPT_CHARS, MAX_FOCUS_LOTS, MAX_TABLE_ROWS, MAX_TEXT_CHARS, AssistantReply, AssistantRequest, Block,
    Citation, CitationKind, CitationLabel, Focus, ItemBlock, Outcome, ParagraphBlock, RouteName, Script,
    SpokenAskRequest, SpokenAssistantReply, StudyLang, StudyLink, TableBlock)

__all__ = [
    "SCHEMA", "MAX_EXCERPT_CHARS", "MAX_FOCUS_LOTS", "MAX_TABLE_ROWS", "MAX_TEXT_CHARS", "AssistantReply",
    "AssistantRequest", "Block", "Citation", "CitationKind", "CitationLabel", "Focus", "ItemBlock", "Outcome",
    "ParagraphBlock", "RouteName", "Script", "SpokenAskRequest", "SpokenAssistantReply", "StudyLang", "StudyLink",
    "TableBlock", "ask", "ask_spoken", "forget", "widget_port", "health",
]

SCHEMA = None  # owns no tables: the assistant state lives in Redis, codes only


def ask(request: AssistantRequest) -> AssistantReply:
    """Run one turn; never raises for a model, tool or store failure."""
    from modules.dalila_assistant import service
    return service.ask(request)


def ask_spoken(request: SpokenAskRequest, *, consent_version: str | None) -> SpokenAssistantReply:
    """The same turn on a transcript, then the checked reply text spoken at level `public`."""
    from modules.dalila_assistant import spoken
    return spoken.ask_spoken(request, consent_version=consent_version)


def forget(device_id: str, conversation_id: str) -> None:
    """Erase the assistant state of this device and conversation, and the guided state it points to."""
    from modules.dalila_assistant import service
    service.forget(device_id, conversation_id)


def widget_port():
    """The conversation port the widget calls; the app installs it."""
    from modules.dalila_assistant import widget_port
    return widget_port.AssistantWidgetPort()


def health() -> ModuleHealth:
    """Module status: `ok` (the state lives in a store, no schema of its own)."""
    return ModuleHealth(module="dalila_assistant", status="ok", db_schema=SCHEMA,
                        details={"functions": ["ask", "ask_spoken", "forget", "widget_port"]})
