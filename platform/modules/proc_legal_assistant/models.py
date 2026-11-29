"""Typed models of the assistant: the question, the sentences (each with its label) and the answer."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from modules.proc_conversation.contract import CONVERSATION_ID_PATTERN

Label = Literal["legal", "contractual", "internal", "recommendation"]
Flag = Literal["to_confirm", "inactive", "fictitious", "simulated", "boundary"]
Nature = Literal["works", "supplies", "services", "studies"]
Category = Literal["works", "it_telecom_studies_and_supplies", "other_supplies_and_services", "other_studies"]
Section = Literal["procedure", "article", "search", "tender"]
SentenceKind = Literal[
    "amount", "category", "procedure", "committee", "invitation", "citation", "article", "search_hit",
    "search_unavailable", "search_empty", "tender_status", "tender_nature", "tender_j120", "tender_legal_end",
    "tender_days_left", "tender_risk",
]
RuleStatus = Literal["active", "to_confirm", "inactive"]

QUESTION_MAX = 2000  # retrieval's query limit
RISK_READERS = frozenset({"procurement_officer", "committee_secretariat", "director_general"})


class Sentence(BaseModel):
    kind: SentenceKind
    text: str
    label: Label
    flags: list[Flag] = Field(default_factory=list)
    rule_id: str | None = None


class Citation(BaseModel):
    rule_id: str | None = None
    text_id: str | None = None
    title: str | None = None
    article: str
    version: str | None = None
    version_basis: Literal["confirmed", "corpus_unconfirmed", "not_loaded"]
    effective_date: date | None = None
    label: Label
    rule_status: RuleStatus
    fictitious: bool = False
    language: Literal["fr", "ar"] = "fr"  # the source text's language, never the reply language
    excerpt: str | None = None


class ConflictFlag(BaseModel):
    kind: Literal["citation_missing", "offer_validity", "nature"]
    subject: str
    source_a: str
    source_b: str


class AnswerConflict(ConflictFlag):
    """A conflict as shown: the raw flag stays for traceability, the caption is code-written in the answer language."""
    caption: str


class SelectedNote(BaseModel):
    id: str
    label: Label
    text: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=QUESTION_MAX)
    language: Literal["fr", "ar", "en"] = "fr"  # the screen's language, used when the question's language is uncertain
    tender: int | None = Field(default=None, ge=1)
    lot: int | None = Field(default=None, ge=1)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)


class AssistantAnswer(BaseModel):
    outcome: Literal["answered", "needs_input"]
    reason: str | None = None
    language: Literal["fr", "ar", "en"] = "fr"
    sections: list[Section] = Field(default_factory=list)
    sentences: list[Sentence] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    conflicts: list[AnswerConflict] = Field(default_factory=list)
    notes: list[SelectedNote] = Field(default_factory=list)
    notes_status: Literal["selected", "none", "unavailable", "not_requested"] = "not_requested"
    remarks: list[str] = Field(default_factory=list)
    prompt: str | None = None
    suggest: Literal["preparation"] | None = None  # read-only hint: the screen may offer the guided preparation
    fictitious_corpus: bool = False
    conversation_id: str | None = None
    level: Literal["confidential"] = "confidential"


class ProcedureAnswer(BaseModel):
    """The procedure and the commission for an amount, written by code from the catalogue (never by a model)."""
    sentences: list[Sentence] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    procedure_outcome: Literal["procedure", "to_confirm_by_person", "undetermined"]
    procedure: str | None = None
    committee: str | None = None
    committee_undetermined: bool = False
    boundary: bool = False
