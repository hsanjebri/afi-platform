"""proc_assistant: Rassed's product agents, built on the `agent` skeleton.

- the Director General briefing: one question in French, Arabic or Tunisian, one answer whose figures all come
  from code (`proc_or` risks, `proc_contracts` deadlines and alerts)
- a model reply is delivered only if it passes the grounding check; otherwise the code answer is delivered
- the confidential data level: only a local model may receive the question or a tool view
- a reminder draft is prepared by code, only on an explicit request naming an alert, and stays « projet à valider »
- the legal assistant (#49): one question about procurement regulations; answers cite article, version, text
"""
import unicodedata
from collections.abc import Collection
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from kernel.health import ModuleHealth
from modules.agent.contract import Step

SCHEMA = None  # the module holds no table

BriefingTopic = Literal["at_risk", "tender", "save_tender", "save_all", "schedule", "what_if", "alerts", "portfolio"]
ReplyLanguage = Literal["fr", "ar", "aeb"]


class _AssistantModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BriefingRequest(_AssistantModel):
    question: str | None = Field(default=None, min_length=1, max_length=4000)
    topic: BriefingTopic | None = None
    reminder_alert_id: int | None = Field(default=None, ge=1)
    language: ReplyLanguage | None = None

    @field_validator("question")
    @classmethod
    def _question_has_a_visible_character(cls, value: str | None) -> str | None:
        if value is not None and not any(ch.isprintable() and not ch.isspace() and unicodedata.category(ch) != "Cf"
                                         for ch in value):
            raise ValueError("the question holds no visible character")
        return value

    @model_validator(mode="after")
    def _one_kind_of_request(self) -> "BriefingRequest":
        asks = self.question is not None or self.topic is not None
        if (self.reminder_alert_id is not None) == asks:
            raise ValueError("send either reminder_alert_id, or a question or a topic")
        return self


class DraftRef(_AssistantModel):
    id: int
    kind: str
    status: str
    label: str


class BriefingReply(_AssistantModel):
    text: str
    outcome: Literal["answered", "code_answer", "needs_input", "out_of_scope", "refused", "unavailable",
                     "tool_failed", "draft_prepared"]
    language: ReplyLanguage
    route: str | None
    model_written: bool
    grounding_problems: list[str] = []
    draft: DraftRef | None = None
    trace: list[Step] = []


class AssistantError(Exception):
    """Base of the errors `brief` raises; it raises nothing else."""


class ReminderNotAllowed(AssistantError):
    """The account holds no draft editor role."""


class ReminderAlertNotFound(AssistantError):
    """No stored alert has this id."""


class ReminderRejected(AssistantError):
    """The alert cannot be the subject of a reminder (for example it is resolved)."""


def brief(request: BriefingRequest, *, actor_id: str, actor_roles: Collection[str]) -> BriefingReply:
    """Answer one question or prepare one reminder draft; raises only the three reminder errors."""
    from modules.proc_assistant import service
    return service.brief(request, actor_id=actor_id, actor_roles=frozenset(actor_roles))


def health() -> ModuleHealth:
    """Module status: `ok` (the module holds no store)."""
    from modules.proc_assistant import service
    return service.health()


# ---------------------------------------------------------------------------
# Legal assistant contract (issue #49)
# ---------------------------------------------------------------------------

class LegalRequest(_AssistantModel):
    """A question addressed to the legal assistant."""
    question: str = Field(min_length=1, max_length=4000)
    language: ReplyLanguage | None = None

    @field_validator("question")
    @classmethod
    def _question_has_a_visible_character(cls, value: str) -> str:
        if not any(ch.isprintable() and not ch.isspace() and unicodedata.category(ch) != "Cf"
                   for ch in value):
            raise ValueError("the question holds no visible character")
        return value


class LegalCitation(_AssistantModel):
    """One article cited verbatim in the reply."""
    text_id: str
    article: str
    version: str
    heading: str
    excerpt: str


class LegalReply(_AssistantModel):
    text: str
    outcome: Literal["cited", "abstained", "out_of_scope", "unavailable"]
    language: ReplyLanguage
    model_written: bool
    citations: list[LegalCitation] = []


def ask_legal(request: LegalRequest) -> LegalReply:
    """Answer one legal question; never raises."""
    from modules.proc_assistant import legal
    return legal.ask(request)


def scope_classify(question: str | None) -> str:
    """Classify a question as ``"off_topic"``, ``"in_scope"`` or ``"uncertain"``.

    Pure function: no I/O, no model.  Exposed through the contract so that
    external packages (e.g. ``app.evaluation``) can reach it without bypassing
    the module boundary.
    """
    from modules.proc_assistant.scope import classify
    return classify(question)
