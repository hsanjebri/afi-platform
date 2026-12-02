"""dalila_conversation public contract: the guided request flow of Dalila and its typed reply.

The state holds codes only (governorate, zone, area, chosen lots, language, script): no free text, no visitor word.
Every lot value of the reply is copied by code from `dalila_tools.rank_lots`; the model writes one short
introduction and may cite the candidate count only. Implementations are imported lazily.
"""
from bisect import bisect_right
from decimal import Decimal
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kernel.health import ModuleHealth
from modules.dalila_learning.contract import MAX_TERM_CHARS


SCHEMA = None  # owns no tables: the dialogue state lives in a store, no table

Lang = Literal["fr", "ar", "en", "de", "tr"]
Step = Literal["governorate", "sector", "zone", "area", "ranked", "done"]
Channel = Literal["web", "widget", "mobile", "unknown"]   # closed set of arrival channels; never a raw string
TagKind = Literal["ZONE", "LOT", "CHOIX", "PDF"]
Outcome = Literal["question", "ranked", "fewer_than_three", "none_found", "restate", "fallback", "forgotten"]

DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]{16,64}$"
CONVERSATION_ID_PATTERN = r"^[0-9a-f]{32}$"
CHOICE_KEY_PATTERN = r"^[a-z_]{1,32}:[0-9a-z_]{1,32}$"
MAX_TEXT_CHARS = 500
MAX_CHOSEN_LOTS = 3
MAX_REQUESTED_AREA = 10_000_000   # team choice, `recommendation`: no source states an upper bound
RANKED_TOP = 3                    # equals `dalila_tools` tools.yaml `ranking.default_top` (asserted by a test)
RESTART_KEY = "flow:restart"
SECTOR_OTHER = "other"            # the "another sector" button; reserved in the catalogue vocabulary
SECTOR_NOT_ASKED = "not_asked"    # what an event carries when the state holds no sector; reserved too
SECTOR_CODE_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"
LANGUAGES: tuple[Lang, ...] = get_args(Lang)
SCRIPTS: tuple[str, ...] = ("latin", "arabic")

# --- what the insights engine may learn from a turn: coded groups only, never the typed surface ---------------------
AreaBand = Literal["lt_1000", "1000_4999", "5000_19999", "20000_99999", "ge_100000", "unknown"]
AREA_BAND_EDGES: tuple[int, ...] = (1_000, 5_000, 20_000, 100_000)   # m2; team choice, `recommendation`: no source
AREA_BANDS: tuple[str, ...] = get_args(AreaBand)
UNMET_OUTCOMES: tuple[Outcome, ...] = ("none_found", "fewer_than_three")      # a search that left the visitor short
UNANSWERED_OUTCOMES: tuple[Outcome, ...] = ("restate", "fallback")            # a turn the guide could not answer
SEARCH_OUTCOMES: tuple[Outcome, ...] = ("ranked", "fewer_than_three", "none_found")
TURN_ANALYSED = "dalila_conversation.turn_analysed"
INSIGHT_EVENTS: tuple[str, ...] = (
    "dalila_conversation.turn_completed",
    "dalila_conversation.search_completed",
    "dalila_conversation.search_unmet",
    TURN_ANALYSED,
)

# --- conversation analysis (#43): four closed lists, chosen by a local decision model, never free text ---------------
AnalysisProfile = Literal["individual", "company", "diaspora", "intermediary", "other", "unknown"]
AnalysisIntent = Literal["browse_lots", "price_and_terms", "procedure", "visit_or_contact", "other", "unknown"]
AnalysisStage = Literal["discovering", "comparing", "deciding", "ready_to_act", "unknown"]
AnalysisSentiment = Literal["positive", "neutral", "negative", "unknown"]
ANALYSIS_PROFILE_CODES: tuple[str, ...] = get_args(AnalysisProfile)
ANALYSIS_INTENT_CODES: tuple[str, ...] = get_args(AnalysisIntent)
ANALYSIS_STAGE_CODES: tuple[str, ...] = get_args(AnalysisStage)   # the investor journey, not the dialogue `Step`
ANALYSIS_SENTIMENT_CODES: tuple[str, ...] = get_args(AnalysisSentiment)
ANALYSIS_UNKNOWN = "unknown"      # a choice below the threshold; a failed call is never `unknown`, it stores nothing
MIN_CONFIDENCE = 0.5              # team choice, `recommendation`: replaced by the threshold of #24 when it exists
MIN_ANALYSIS_LETTERS = 3          # a typed turn with fewer letters carries nothing to analyse


class DialogueState(BaseModel):
    """What a device remembers: codes and references only, no text and no visitor word.

    One exception: `pending_term` holds at most one typed term, in its normal form, that passed the full learning
    capture scan (strict character set, then the guards outbound scan on the raw and the normalized text). It is
    kept only until the visitor's next turn at the same step (or the idle TTL) and cleared by every transition,
    restart and spoken turn. Nothing else the visitor typed is ever kept.
    """
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    step: Step = "governorate"
    governorate_id: int | None = Field(default=None, ge=1)
    sector_code: str | None = Field(default=None, pattern=SECTOR_CODE_PATTERN)
    zone_code: int | None = Field(default=None, ge=1)
    requested_area: int | None = Field(default=None, ge=1, le=MAX_REQUESTED_AREA)
    shown_lot_ids: tuple[int, ...] = Field(default=(), max_length=RANKED_TOP)
    shown_lot_numbers: tuple[str | None, ...] = Field(default=(), max_length=RANKED_TOP)   # AFI's numbers, parallel
    chosen_lot_ids: tuple[int, ...] = Field(default=(), max_length=MAX_CHOSEN_LOTS)
    language: Lang = "fr"
    script: Literal["latin", "arabic"] = "latin"
    pending_term: str | None = Field(default=None, max_length=MAX_TERM_CHARS)
    pending_step: Literal["governorate", "zone"] | None = None

    @model_validator(mode="after")
    def _numbers_parallel_to_ids(self):
        # 0 for a state saved before this field; else one number (or None) per shown lot id
        if len(self.shown_lot_numbers) not in (0, len(self.shown_lot_ids)):
            raise ValueError("shown_lot_numbers is empty or parallel to shown_lot_ids")
        return self


class TurnAnalysis(BaseModel):
    """What the analysis of one typed turn keeps: four codes, no text, no conversation id."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    profile: AnalysisProfile
    intent: AnalysisIntent
    stage: AnalysisStage
    sentiment: AnalysisSentiment


class ChoiceOption(BaseModel):
    """A button: its key is what comes back, its label is written by code in every language."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    key: str = Field(pattern=CHOICE_KEY_PATTERN)
    labels: dict[str, str]           # one label per language of `LANGUAGES`, all required
    value: int | None                # the code written into the state; None means "any"

    @model_validator(mode="after")
    def _every_language(self):
        if set(self.labels) != set(LANGUAGES):
            raise ValueError("a label is written in every language")
        if not all(self.labels[language].strip() for language in LANGUAGES):
            raise ValueError("a label is never blank")
        return self


class Tag(BaseModel):
    """An opaque marker of the screen; its reference is code-owned."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    kind: TagKind
    ref: int | str
    label: str | None = Field(default=None, max_length=32)   # text the screen shows; None shows `ref`


class RankedLotView(BaseModel):
    """One ranked lot, copied field by field from `dalila_tools.RankedLot`; never recomputed."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    rank: int = Field(ge=1)
    lot_id: int = Field(ge=1)
    lot_number: str | None = None    # AFI's lot number, copied; never computed
    zone_code: int | None
    zone_name_fr: str | None
    zone_name_ar: str | None
    area: int | None
    score: Decimal
    max_score: Decimal


class ConverseRequest(BaseModel):
    """One turn: either typed text or the key of a button, never both and never neither."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    text: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_CHARS)
    choice: str | None = Field(default=None, pattern=CHOICE_KEY_PATTERN)
    language: Lang | None = None   # the screen locale; None keeps the stored/detected one
    channel: Channel = "unknown"   # where the turn came from; an old client sends none

    @model_validator(mode="after")
    def _one_of_text_or_choice(self):
        if (self.text is None) == (self.choice is None):
            raise ValueError("a turn holds either text or a choice")
        return self


class ResumeRequest(BaseModel):
    """Opening a kept conversation: the screen's ids and locale, no text and no button."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)
    language: Lang | None = None   # the screen locale; None keeps the stored one


class ConverseReply(BaseModel):
    """What the screen shows: a code-written text, code-built cards, buttons and tags. No price, no date."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)
    step: Step
    text: str
    language: Lang                   # the language the text and the labels are written in
    tags: list[Tag] = Field(default_factory=list)
    choices: list[ChoiceOption] = Field(default_factory=list)
    ranked: list[RankedLotView] = Field(default_factory=list)
    candidates: int | None = Field(default=None, ge=0)
    outcome: Outcome
    model_written: bool
    grounding_problems: list[str] = Field(default_factory=list)
    simulated: bool = False
    requested_area: int | None = Field(default=None, ge=1, le=MAX_REQUESTED_AREA)   # the area the guide ranked on


class SpokenRequest(BaseModel):
    """A spoken turn (#34): the words the voice module heard, already shown to the visitor."""
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    transcript: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    language: Lang | None = None
    channel: Channel = "unknown"


class SpokenReply(BaseModel):
    """The turn's reply, the button the words matched (None: they went in as typed text) and the spoken reply."""

    reply: ConverseReply
    matched_choice: str | None = None
    audio_b64: str | None = None   # the spoken reply (WAV), base64; None when it could not be spoken
    audio_mime: str | None = None
    spoken: bool = False


def area_band(area: int | None) -> AreaBand:
    """The band of a requested surface; `unknown` for no surface or a surface below one (never a valid request).

    Each lower edge belongs to the band above it: 999 is `lt_1000`, 1000 is `1000_4999`.
    """
    if area is None or area < 1:
        return "unknown"
    return AREA_BANDS[bisect_right(AREA_BAND_EDGES, area)]


def should_analyse(text: str, *, is_button: bool) -> bool:
    """True for a typed turn of at least `MIN_ANALYSIS_LETTERS` letters; buttons and bare numbers are skipped."""
    from modules.dalila_conversation import turn_analysis
    return turn_analysis.should_analyse(text, is_button=is_button)


def analyse_turn(redacted_text: str) -> TurnAnalysis | None:
    """Profile, intent, stage and sentiment of an already redacted turn, from four local decision calls.

    A choice below `MIN_CONFIDENCE` is `unknown`. None when a call fails, is refused or the payload would change
    when redacted again: nothing is stored then, a failure never looks like `unknown`."""
    from modules.dalila_conversation import turn_analysis
    return turn_analysis.analyse_turn(redacted_text)


def sector_step_active() -> bool:
    """True when the incentive vocabulary lists at least one sector, so the flow asks the sector after the governorate."""
    from modules.dalila_conversation import choices
    return choices.sectors_offered()


def converse(request: ConverseRequest) -> ConverseReply:
    """Run one turn of the guided flow; never raises for a model, tool or store failure."""
    from modules.dalila_conversation import service
    return service.converse(request)


def resume(request: ResumeRequest) -> ConverseReply:
    """The reply of the current step of a kept conversation; never calls the model.

    An unknown or expired id gives a fresh conversation with a new id (as `memory.begin`), so a stale browser can
    never resume someone else's state.
    """
    from modules.dalila_conversation import service
    return service.resume(request)


def converse_spoken(request: SpokenRequest) -> SpokenReply:
    """A spoken turn: the transcript matched to an offered button (else typed text), the normal turn, then the
    reply spoken in Dalila's voice at level `public`. A failed synthesis leaves a text reply; never raises for it."""
    from modules.dalila_conversation import spoken
    from modules.dalila_conversation import service
    return spoken.converse_spoken(request, converse=lambda turn: service.converse(turn, source="speech"),
                                  resume=resume)


def forget(device_id: str, conversation_id: str) -> None:
    """Erase the dialogue state of this device and conversation; unknown keys are ignored."""
    from modules.dalila_conversation import memory
    memory.forget(device_id, conversation_id)


def health() -> ModuleHealth:
    """Module status: `ok` (the state lives in a store, no schema of its own)."""
    return ModuleHealth(module="dalila_conversation", status="ok", db_schema=SCHEMA,
                        details={"functions": ["converse", "resume", "forget", "converse_spoken", "area_band",
                                     "sector_step_active", "should_analyse", "analyse_turn"]})
