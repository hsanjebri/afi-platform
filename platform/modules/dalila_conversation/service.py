"""dalila_conversation service: one turn of the guided request flow, from the button to the three ranked lots.

Order of a turn: memory, language, the choice or the typed surface read by code, the transition, the agent call
at the ranking step, the rewrite, the gate on the final text, then the tags and the buttons. No lot value is ever
written by the model: the cards are copied by code from the one `rank_lots` output the agent saw.
"""
import logging
from typing import Literal

from modules.agent import contract as agent
from modules.dalila_conversation import choices, flow, gate, memory, parse, render, tags
from modules.dalila_conversation.contract import (
    RANKED_TOP, ConverseReply, ConverseRequest, DialogueState, Outcome, ResumeRequest,
)
from modules.dalila_conversation.spec import build_spec
from modules.dalila_conversation.texts import DALILA_TEXTS, RANK_QUESTION, TEXTS
from modules.dalila_tools import contract as tools
from modules.dalila_tools.contract import TOOL_LEVEL, RankingResult
from modules.language import contract as language

log = logging.getLogger("dalila_conversation")

Script = Literal["latin", "arabic"]

_DETECTED: dict[str, tuple[str, str]] = {
    "fr": ("fr", "latin"), "en": ("fr", "latin"),
    "ar": ("ar", "arabic"), "aeb": ("ar", "arabic"), "arq": ("ar", "arabic"), "ayl": ("ar", "arabic"),
}
_QUESTIONS = {
    "governorate": "question_governorate",
    "zone": "question_zone",
    "area": "question_area",
}


def _language_of(text: str) -> tuple[str | None, str | None, str]:
    """(reply language, script, text to parse) of a typed text; detection and Arabizi conversion by code."""
    try:
        detection = language.detect(text, level=TOOL_LEVEL, use_model=False)
    except Exception as exc:
        log.warning("language detection failed: %s", type(exc).__name__)
        return None, None, text
    language_code = detection.language
    if language_code is None:
        return None, None, text
    reply_language, script = _DETECTED.get(language_code, ("fr", "latin"))
    converted = text
    if language_code == "aeb" and detection.script == "Latn":
        try:
            converted = language.arabizi_to_arabic(text, level=TOOL_LEVEL, refine=False).text
        except Exception as exc:
            log.warning("arabizi conversion failed: %s", type(exc).__name__)
    return reply_language, script, converted


def _rewrite(intro: str, state: DialogueState) -> str:
    """The introduction in the visitor's Arabic script; the original is kept when the rewrite is refused."""
    if state.script != "arabic":
        return intro
    try:
        return language.rewrite_reply(intro, "ar", "Arab", level=TOOL_LEVEL).text
    except Exception as exc:
        log.warning("reply rewrite failed: %s", type(exc).__name__)
        return intro


def _count_outcome(count: int) -> Outcome:
    """The outcome a candidate count gives: none, honest partial list, or a full ranking."""
    if count == 0:
        return "none_found"
    return "ranked" if count >= RANKED_TOP else "fewer_than_three"


def _safe_choices(state: DialogueState, *, widen: bool = False) -> list:
    """The buttons of the step; a data failure gives none rather than an error to the visitor."""
    try:
        return choices.widen_choices(state) if widen else choices.choices_for(state)
    except Exception as exc:
        log.warning("choices unavailable: %s", type(exc).__name__)
        return []


def _question(state: DialogueState, conversation_id: str, outcome: Outcome, *, area_unclear: bool = False,
              widen: bool = False) -> ConverseReply:
    key = "restate_area" if area_unclear else _QUESTIONS.get(state.step, "restate_choice")
    text = TEXTS[key][state.language] if not widen else TEXTS["none_found"][state.language]
    return ConverseReply(
        conversation_id=conversation_id, step=state.step, text=text, tags=tags.for_reply(state, []),
        choices=_safe_choices(state, widen=widen), outcome=outcome, model_written=False,
    )


def _unavailable(state: DialogueState, conversation_id: str) -> ConverseReply:
    """The data or the tool is not reachable: a code-written text, never an error to the visitor."""
    return ConverseReply(
        conversation_id=conversation_id, step=state.step, text=DALILA_TEXTS["unavailable"][state.language],
        tags=tags.for_reply(state, []), choices=_safe_choices(state), outcome="fallback", model_written=False,
    )


def _ranking_context(state: DialogueState) -> dict:
    """Every `RankingInput` field: the eight values come from the state and from code, never from the model."""
    return {
        "zone_code": state.zone_code,
        "governorate_id": state.governorate_id,
        "state_code": None,
        "nature_code": None,
        "min_area": None,
        "max_area": None,
        "requested_area": state.requested_area,
        "top": RANKED_TOP,
    }


def _ranked_by_code(state: DialogueState, conversation_id: str, *, ranking: RankingResult | None = None,
                    outcome: Outcome | None = None) -> tuple[DialogueState, ConverseReply]:
    """The ranked step drawn by code alone: cards, honest count text, no model call.

    Used by a thin zone (fewer than `RANKED_TOP` candidates) and by a resumed conversation, so one path writes the
    count texts. `shown_lot_ids` is refreshed from the ranking the cards come from.
    """
    if ranking is None:
        try:
            ranking = tools.rank_lots(**_ranking_context(state))
        except Exception as exc:
            log.warning("ranking unavailable: %s", type(exc).__name__)
            return state, _unavailable(state, conversation_id)
    ranked = render.ranked_views(ranking)
    count = ranking.candidates
    state = state.model_copy(update={"shown_lot_ids": tuple(view.lot_id for view in ranked)})
    if count == 0:
        text = render.code_text(state.language, "none_found")
    elif count < RANKED_TOP:
        text = render.code_text(state.language, "fewer_than_three", count)
    else:
        text = render.code_text(state.language, "intro_fallback")
    effective = outcome or ("fallback" if count >= RANKED_TOP else _count_outcome(count))
    return state, ConverseReply(
        conversation_id=conversation_id, step="ranked", text=text, tags=tags.for_reply(state, ranked),
        choices=_safe_choices(state, widen=count == 0), ranked=ranked, candidates=count, outcome=effective,
        model_written=False,
    )


def _ranked(state: DialogueState, conversation_id: str) -> tuple[DialogueState, ConverseReply]:
    """The ranking step: code ranks first; the model writes only for three candidates or more, behind the gate."""
    context = _ranking_context(state)
    try:
        ranking = tools.rank_lots(**context)
    except Exception as exc:
        log.warning("ranking unavailable: %s", type(exc).__name__)
        return state, _unavailable(state, conversation_id)
    count = ranking.candidates
    if count < RANKED_TOP:
        # no model call at all: the words would be thrown away and the facts already come from the code
        return _ranked_by_code(state, conversation_id, ranking=ranking)
    reply = agent.run(build_spec(state.language), agent.AgentRequest(
        question=RANK_QUESTION[state.language], language=state.language, level=TOOL_LEVEL, context=context))
    agent_ranking = reply.outputs.get("rank_lots")
    if not isinstance(agent_ranking, RankingResult):
        agent_ranking = None
    ranked = render.ranked_views(ranking)
    state = state.model_copy(update={"shown_lot_ids": tuple(view.lot_id for view in ranked)})
    model_written = reply.outcome == "answered" and bool(reply.text.strip())
    intro = reply.text if model_written else render.code_text(state.language, "intro_fallback")
    if model_written:
        intro = _rewrite(intro, state)
    problems = gate.gate_problems(intro, reply, ranking, agent_ranking) if model_written else []
    if problems:
        log.info("introduction refused: %s", ",".join(problems))
        intro, model_written = render.code_text(state.language, "intro_fallback"), False
    effective = "fallback" if problems else _count_outcome(count)
    return state, ConverseReply(
        conversation_id=conversation_id, step="ranked", text=intro, tags=tags.for_reply(state, ranked),
        choices=_safe_choices(state, widen=count == 0), ranked=ranked, candidates=count, outcome=effective,
        model_written=model_written, grounding_problems=problems,
    )


def _done(state: DialogueState, conversation_id: str) -> tuple[DialogueState, ConverseReply]:
    return state, ConverseReply(
        conversation_id=conversation_id, step="done", text=TEXTS["done"][state.language],
        tags=tags.for_reply(state, []), choices=_safe_choices(state), outcome="question", model_written=False,
    )


def _advance(state: DialogueState, conversation_id: str) -> tuple[DialogueState, ConverseReply]:
    if state.step == "ranked":
        return _ranked(state, conversation_id)
    if state.step == "done":
        return _done(state, conversation_id)
    if state.step == "area":
        # the surface is typed, not chosen: the only button is the global restart
        return state, ConverseReply(
            conversation_id=conversation_id, step="area", text=TEXTS["question_area"][state.language],
            tags=tags.for_reply(state, []), choices=_safe_choices(state), outcome="question", model_written=False,
        )
    buttons = _safe_choices(state)
    if not buttons:
        return state, _question(state, conversation_id, "none_found", widen=True)
    return state, ConverseReply(
        conversation_id=conversation_id, step=state.step, text=TEXTS[_QUESTIONS[state.step]][state.language],
        tags=tags.for_reply(state, []), choices=buttons, outcome="question", model_written=False,
    )


def _with_language(state: DialogueState, language: str | None) -> DialogueState:
    """The state carrying the screen locale; `None` keeps the stored one."""
    if language is None:
        return state
    return state.model_copy(update={"language": language, "script": "arabic" if language == "ar" else "latin"})


def _remember_typed_term(request: ConverseRequest, conversation_id: str) -> None:
    """Keep a typed word that the flow did not understand, only when it could become evidence (learning loop)."""
    try:
        from modules.dalila_learning import contract as learning
        if request.text is not None and learning.is_capturable(request.text):
            memory.remember_term(request.device_id, conversation_id, request.text)
    except Exception as exc:
        log.warning("typed term not kept: %s", type(exc).__name__)


def _capture_resolved_term(request: ConverseRequest, conversation_id: str, key: str) -> None:
    """A zone button after a typed word: that pair is the learning loop's evidence. Never blocks the turn."""
    try:
        kind, _, code = key.partition(":")
        if kind != "zone" or not code.isdigit():
            return    # `zone:any`, governorates and lots name no concept
        term = memory.take_term(request.device_id, conversation_id)
        if term is None:
            return
        from modules.dalila_learning import contract as learning
        learning.capture(term_raw=term, concept_iri=learning.concept_for_zone(int(code)),
                         conversation_id=conversation_id, typed=True)
    except Exception as exc:
        log.warning("evidence not captured: %s", type(exc).__name__)


def _turn(request: ConverseRequest, state: DialogueState, conversation_id: str,
          evidence: bool = True) -> tuple[DialogueState, ConverseReply]:
    """One turn of the flow.

    `request.language` is the screen locale: when it is set, it is written into the state before the turn, so the
    reply text follows the labels on the screen. Typed-text detection still converts Arabizi digits for parsing but
    does not change the language in that case. `None` keeps the stored or detected one.
    """
    state = _with_language(state, request.language)
    if request.text is not None:
        reply_language, script, text = _language_of(request.text)
        if request.language is None and reply_language is not None and script is not None:
            state = state.model_copy(update={"language": reply_language, "script": script})
        if state.step != "area":
            reply = _question(state, conversation_id, "restate")
            if evidence:
                _remember_typed_term(request, conversation_id)
            return state, reply
        area = parse.read_area(text)
        if area is None or area == parse.UNCLEAR:
            return state, _question(state, conversation_id, "restate", area_unclear=True)
        return _advance(flow.next_state(state, area=area), conversation_id)
    offered = _safe_choices(state)
    picked = next((option for option in offered if option.key == request.choice), None)
    if picked is None:
        return state, _question(state, conversation_id, "restate")
    try:
        moved = flow.next_state(state, choice=picked)
    except flow.TransitionRefused:
        return state, _question(state, conversation_id, "restate")
    moved_reply = _advance(moved, conversation_id)
    if evidence:
        _capture_resolved_term(request, conversation_id, picked.key)
    return moved_reply


def resume(request: ResumeRequest) -> ConverseReply:
    """The current step of a kept conversation, redrawn by code; never calls the model, never raises."""
    state, conversation_id = memory.begin(request.device_id, request.conversation_id)
    state = _with_language(state, request.language)
    try:
        if state.step == "ranked":
            state, reply = _ranked_by_code(state, conversation_id)
        elif state.step == "done":
            state, reply = _done(state, conversation_id)
        else:
            state, reply = _advance(state, conversation_id)
    except Exception as exc:
        log.warning("resume failed: %s", type(exc).__name__)
        reply = _unavailable(state, conversation_id)
    memory.save(request.device_id, reply.conversation_id, state)
    return reply


def converse(request: ConverseRequest, *, evidence: bool = True) -> ConverseReply:
    """One turn; a model, tool or store failure gives a code-written reply, never an exception.

    `evidence=False` (a spoken turn) never feeds the learning loop: only typed words count.
    """
    state, conversation_id = memory.begin(request.device_id, request.conversation_id)
    try:
        state, reply = _turn(request, state, conversation_id, evidence)
    except Exception as exc:
        log.warning("turn failed: %s", type(exc).__name__)
        state, reply = DialogueState(language=state.language, script=state.script), _unavailable(state,
                                                                                               conversation_id)
    memory.save(request.device_id, reply.conversation_id, state)
    log.info("turn step=%s outcome=%s cards=%s model=%s", reply.step, reply.outcome, len(reply.ranked),
             reply.model_written)
    return reply
