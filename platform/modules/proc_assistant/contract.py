"""proc_assistant: Rassed's product agents, built on the `agent` skeleton.

- the Director General briefing: one question in French, Arabic or Tunisian, one answer whose figures all come
  from code (`proc_or` risks, `proc_contracts` deadlines and alerts)
- a model reply is delivered only if it passes the grounding check; otherwise the code answer is delivered
- the confidential data level: only a local model may receive the question or a tool view
- a reminder draft is prepared by code, only on an explicit request naming an alert, and stays « projet à valider »
"""
import unicodedata
from collections.abc import Collection
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from kernel.health import ModuleHealth
from modules.agent.contract import Fact, Step
from modules.proc_contracts.contract import AlertLevel, BriefingDelivery
from modules.proc_conversation.contract import CONVERSATION_ID_PATTERN
from modules.proc_or.contract import SaveStatus

SCHEMA = None  # the module holds no table

BriefingTopic = Literal["at_risk", "tender", "save_tender", "save_all", "schedule", "what_if", "alerts", "portfolio",
                        "execution_status"]
ReplyLanguage = Literal["fr", "ar", "aeb", "en"]

# Who reads offer-expiry risk and decision-model outputs in the briefing (#162). Kept equal to
# `GET /tenders/{n}/risk` (`app/access.py`), `insights` and the legal assistant by a test in `app/tests`.
RISK_READERS: frozenset[str] = frozenset({"procurement_officer", "committee_secretariat", "director_general"})
# The topics whose tool emits risk or a PLANNING-only decision-model output; every other topic is open to the
# briefing's whole audience.
RISK_TOPICS: frozenset[str] = frozenset({"at_risk", "tender", "save_tender", "save_all", "what_if", "schedule"})


def can_read_risk(roles: Collection[str]) -> bool:
    """True when at least one role is in `RISK_READERS`; an empty collection is False."""
    return bool(frozenset(roles) & RISK_READERS)


class _AssistantModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BriefingRequest(_AssistantModel):
    question: str | None = Field(default=None, min_length=1, max_length=4000)
    topic: BriefingTopic | None = None
    reminder_alert_id: int | None = Field(default=None, ge=1)
    language: ReplyLanguage | None = None
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)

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
    conversation_id: str | None = None


class AssistantError(Exception):
    """Base of the errors `brief` raises; it raises nothing else."""


# ---- morning audio briefing (#88): facts by code, sentences by a French template ----
class BriefingAlert(_AssistantModel):
    """One alert the day's sync raised or moved, as the briefing may name it."""
    lot_label: str                   # "AO 11, lot 2"
    milestone: str                   # French label, e.g. "J120"
    level: AlertLevel
    action: Literal["raised", "level_changed"]
    due: date
    days_left: int
    kind: Literal["legal", "contractual", "internal", "recommendation"]
    rule_status: Literal["active", "to_confirm", "inactive"] = "active"


class BriefingLot(_AssistantModel):
    """One critical lot as the briefing may name it; no amount, no bidder, no object."""
    lot_id: str
    lot_label: str
    risk: float | None
    risk_display: str
    expired: bool
    j120: date | None
    days_left: int | None
    simulated: bool


class BriefingSave(_AssistantModel):
    """The model's recommendation for the worst lot, labelled as such (never a decision)."""
    status: SaveStatus
    actions: list[str] = []          # SaveAction.description of options[0], or the alternatives
    kind: Literal["recommendation"] = "recommendation"
    label: Literal["simulé"] = "simulé"


class MorningBriefingFacts(_AssistantModel):
    as_of: date
    new_alerts: list[BriefingAlert] = []
    turned_critical: list[BriefingLot] = []
    critical_total: int = 0
    worst: BriefingLot | None = None
    worst_save: BriefingSave | None = None
    uncomputed_total: int = 0
    risks_available: bool = True     # False: the risk computation raised, no risk figure in the text
    save_available: bool = True      # False: save_tender raised, no recommendation in the text
    label: Literal["simulé"] = "simulé"


class MorningBriefing(_AssistantModel):
    as_of: date
    text: str
    facts: MorningBriefingFacts
    level: Literal["internal"] = "internal"     # the only level the TTS models are cleared for (D1)
    est_seconds: int
    truncated: bool = False
    grounding_facts: list[Fact] = []            # every display the text may contain (tool facts)


def gather_briefing_facts(as_of: date | None = None, *, settings=None) -> MorningBriefingFacts:
    """Alerts changed today + critical lots + the worst lot and its save options, all from the contracts.
    A risk or save failure leaves that section out; nothing is invented."""
    from modules.proc_assistant import morning_briefing
    return morning_briefing.gather_briefing_facts(as_of, settings=settings)


def compose_morning_briefing(facts: MorningBriefingFacts) -> MorningBriefing:
    """Pure: the French sentences from the facts, within the 900-character budget, with the grounding facts."""
    from modules.proc_assistant import morning_briefing
    return morning_briefing.compose_morning_briefing(facts)


class BriefingAudio(_AssistantModel):
    """One spoken briefing, held in memory. Never store it, log it or put it in a task result."""
    audio: bytes = Field(repr=False)
    mime_type: str
    duration_ms: int
    duration_ok: bool              # 45_000..75_000 ms


class MorningBriefingReport(_AssistantModel):
    """What the job did. Never the text and never the audio: the Celery result backend is Redis."""
    as_of: date
    chars: int
    est_seconds: int
    truncated: bool
    audio: Literal["spoken", "refused", "no_voice", "failed"]
    duration_ms: int | None = None
    duration_ok: bool | None = None
    delivery: BriefingDelivery | None = None


def speak_morning_briefing(briefing: MorningBriefing) -> tuple[BriefingAudio | None, str]:
    """Speak the briefing at `internal` (the only level the TTS models are cleared for): the audio and a status
    in spoken | refused | no_voice | failed. Never raises."""
    from modules.proc_assistant import morning_briefing
    return morning_briefing.speak_morning_briefing(briefing)


def run_morning_briefing(as_of: date | None = None, *, sender=None, notifier=None) -> MorningBriefingReport:
    """Gather, compose, speak and deliver to the `director_general` role; text alone when speech is unavailable.
    Internal information that decides nothing (BF18)."""
    from modules.proc_assistant import morning_briefing
    return morning_briefing.run_morning_briefing(as_of, sender=sender, notifier=notifier)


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


def briefing_agent_spec(reply_language: str = "fr", *, can_read_risk: bool = False):
    """The briefing agent exactly as `brief` routes with it (every route, no topic shortcut): the decision-model
    benchmark builds its route requests from this spec (#24). Returns an agent `AgentSpec`."""
    from modules.proc_assistant import briefing
    return briefing.build_spec(reply_language, None, can_read_risk=can_read_risk)


def health() -> ModuleHealth:
    """Module status: `ok` (the module holds no store)."""
    from modules.proc_assistant import service
    return service.health()
