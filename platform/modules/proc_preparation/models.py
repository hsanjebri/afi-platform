"""Typed models of the guided tender preparation: the input the client sends back every turn, the question asked,
the dated steps, the documents and the answer. The estimated amount is confidential and lives in these models only."""
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.proc_contracts.contract import PlanLineCheck
from modules.proc_legal_assistant.contract import QUESTION_MAX, Citation, Label, Nature

Missing = Literal["nature", "it_marker", "amount", "quantity_lots", "delivery_date", "planned_opening", "budget_line",
                  "in_plan"]
# the order the items are asked in, one per turn
ORDER: tuple[Missing, ...] = ("nature", "it_marker", "amount", "quantity_lots", "delivery_date", "planned_opening",
                              "budget_line", "in_plan")
# "je ne sais pas" is accepted for these; the nature, the IT marker and the amount decide the rules and cannot be skipped
SKIPPABLE: frozenset[Missing] = frozenset({"quantity_lots", "delivery_date", "planned_opening", "budget_line", "in_plan"})

Problem = Literal["unreadable", "amount_ambiguous", "amount_too_precise", "amount_not_positive", "date_in_past",
                  "delivery_before_opening"]
StepName = Literal["publication", "commission_invitation", "opening", "evaluation", "approval", "notification", "j60",
                   "j90", "j120"]
SentenceKind = Literal["amount", "category", "procedure", "committee", "invitation", "citation", "article",
                       "plan_check", "step", "document", "closing"]
StepFlag = Literal["to_confirm", "inactive", "fictitious", "simulated", "boundary"]


class PreparationInput(BaseModel):
    """The whole state of one preparation. The client sends it back every turn: the server keeps nothing, because it
    holds the estimated amount (confidential)."""
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=QUESTION_MAX)  # the first sentence, also the plan-check text
    language: Literal["fr", "ar", "en"] = "fr"
    answering: Missing | None = None   # the item the person is answering now
    answer: str | None = Field(default=None, max_length=300)
    nature: Nature | None = None
    it: bool | None = None
    estimated_ttc: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=3, allow_inf_nan=False)
    quantity: int | None = Field(default=None, ge=1, le=1_000_000)
    lots: int | None = Field(default=None, ge=1, le=100)
    delivery_by: date | None = None
    planned_opening: date | None = None
    budget_line: str | None = Field(default=None, max_length=200)
    in_plan: bool | None = None
    skipped: list[Missing] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> "PreparationInput":
        refused = [item for item in self.skipped if item not in SKIPPABLE]
        if refused:
            raise ValueError(f"cannot be skipped: {', '.join(refused)}")
        if self.answer is not None and self.answering is None:
            raise ValueError("an answer needs the item it answers")
        return self


class Choice(BaseModel):
    value: str
    label: str


class PreparationQuestion(BaseModel):
    missing: Missing
    prompt: str
    choices: list[Choice] = Field(default_factory=list)
    skippable: bool
    problem: Problem | None = None   # set when the previous answer could not be used
    problem_text: str | None = None


class PreparationSentence(BaseModel):
    kind: SentenceKind
    text: str
    label: Label
    flags: list[StepFlag] = Field(default_factory=list)
    rule_id: str | None = None


class PlannedStep(BaseModel):
    step: StepName
    due: date | None = None
    rule_id: str | None = None
    label: Label
    flags: list[str] = Field(default_factory=list)   # rule flags as the catalogue gives them, e.g. holidays_unknown_for_year:2028
    reason_if_none: str | None = None                # why there is no date: shown as « à confirmer » plus this reason


class DocumentItem(BaseModel):
    doc: str
    title: str
    article: str | None = None
    version: str | None = None
    label: Label
    flags: list[str] = Field(default_factory=list)


class PreparationAnswer(BaseModel):
    outcome: Literal["needs_input", "prepared"]
    state: PreparationInput            # the merged input the client sends back next turn
    question: PreparationQuestion | None = None
    sentences: list[PreparationSentence] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    procedure_outcome: str | None = None
    procedure: str | None = None
    committee: str | None = None
    steps: list[PlannedStep] = Field(default_factory=list)
    documents: list[DocumentItem] = Field(default_factory=list)
    plan_check: PlanLineCheck | None = None
    level: Literal["confidential"] = "confidential"
