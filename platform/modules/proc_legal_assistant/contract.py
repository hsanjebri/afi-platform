"""proc_legal_assistant public contract: `ask` and the models of the legal assistant."""
from kernel.health import ModuleHealth
from modules.proc_legal_assistant.models import (
    QUESTION_MAX, RISK_READERS, AskRequest, AssistantAnswer, Category, Citation, ConflictFlag, Flag, Label, Nature,
    ProcedureAnswer, RuleStatus, Section, SelectedNote, Sentence, SentenceKind,
)
from modules.proc_legal_assistant.intent import is_preparation_request
from modules.proc_legal_assistant.nature import category_of, detect_it, detect_nature
from modules.proc_legal_assistant.parsing import read_amount, read_quantity
from modules.proc_legal_assistant.service import ask, procedure_answer

SCHEMA = "proc_legal_assistant"  # reserved: the assistant stores nothing

__all__ = ["QUESTION_MAX", "RISK_READERS", "SCHEMA", "AskRequest", "AssistantAnswer", "Category", "Citation",
           "ConflictFlag", "Flag", "Label", "ModuleHealth", "Nature", "ProcedureAnswer", "RuleStatus", "Section",
           "SelectedNote", "Sentence", "SentenceKind", "ask", "category_of", "detect_it", "detect_nature", "health",
           "is_preparation_request", "procedure_answer", "read_amount", "read_quantity"]


def health() -> ModuleHealth:
    from modules.proc_legal_assistant.service import health as _health
    return _health(SCHEMA)
