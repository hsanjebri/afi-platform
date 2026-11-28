"""proc_legal_assistant public contract: `ask` and the models of the legal assistant."""
from kernel.health import ModuleHealth
from modules.proc_legal_assistant.models import (
    QUESTION_MAX, RISK_READERS, AskRequest, AssistantAnswer, Category, Citation, ConflictFlag, Flag, Label, Nature,
    RuleStatus, Section, SelectedNote, Sentence, SentenceKind,
)
from modules.proc_legal_assistant.service import ask

SCHEMA = "proc_legal_assistant"  # reserved: the assistant stores nothing

__all__ = ["QUESTION_MAX", "RISK_READERS", "SCHEMA", "AskRequest", "AssistantAnswer", "Category", "Citation",
           "ConflictFlag", "Flag", "Label", "ModuleHealth", "Nature", "RuleStatus", "Section", "SelectedNote",
           "Sentence", "SentenceKind", "ask", "health"]


def health() -> ModuleHealth:
    from modules.proc_legal_assistant.service import health as _health
    return _health(SCHEMA)
