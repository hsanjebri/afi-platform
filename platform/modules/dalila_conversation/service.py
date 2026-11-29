"""dalila_conversation service: one turn of the guided request flow, from the button to the three ranked lots.

Order of a turn: memory, language, the choice or the typed surface read by code, the transition, the agent call
at the ranking step, the rewrite, the gate on the final text, then the tags and the buttons. No lot value is ever
written by the model: the cards are copied by code from the one `rank_lots` output the agent saw.
"""
import hashlib
import logging
from typing import Literal

from modules.agent import contract as agent
from modules.dalila_conversation import (
    answers, choices, draft_answer, flow, gate, insight_events, match, memory, parse, render, route_free_text, tags,
)
from modules.dalila_conversation.contract import (
    RANKED_TOP, ConverseReply, ConverseRequest, DialogueState, Outcome, ResumeRequest,
)
from modules.dalila_conversation.free_texts import FREE_TEXTS
from modules.dalila_conversation.spec import build_spec
from modules.dalila_conversation.texts import DALILA_TEXTS, RANK_QUESTION, TEXTS
from modules.dalila_learning import contract as learning
from modules.dalila_learning.contract import CONVERSATION_REF_CHARS, ConceptRef
from modules.dalila_tools import contract as tools
from modules.inference import contract as inference
from modules.dalila_tools.contract import TOOL_LEVEL, RankingResult
from modules.language import contract as language

log = logging.getLogger("dalila_conversation")

Script = Literal["latin", "arabic"]
Source = Literal["typed", "speech"]

_DETECTED: dict[str, tuple[str, str]] = {
    "fr": ("fr", "latin"), "en": ("en", "latin"), "de": ("de", "latin"), "tr": ("tr", "latin"),
    "ar": ("ar", "arabic"), "aeb": ("ar", "arabic"), "arq": ("ar", "arabic"), "ayl": ("ar", "arabic"),
}
_QUESTIONS = {
    "governorate": "question_governorate",
    "sector": "question_sector",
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
        language=state.language,
        conversation_id=conversation_id, step=state.step, text=text, tags=tags.for_reply(state, []),
        choices=_safe_choices(state, widen=widen), outcome=outcome, model_written=False,
    )


def _unavailable(state: DialogueState, conversation_id: str) -> ConverseReply:
    """The data or the tool is not reachable: a code-written text, never an error to the visitor."""
    return ConverseReply(
        language=state.language,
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
        language=state.language,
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
    problems = gate.gate_problems(intro, reply, ranking, agent_ranking, state.language) if model_written else []
    if problems:
        log.info("introduction refused: %s", ",".join(problems))
        intro, model_written = render.code_text(state.language, "intro_fallback"), False
    effective = "fallback" if problems else _count_outcome(count)
    return state, ConverseReply(
        language=state.language,
        conversation_id=conversation_id, step="ranked", text=intro, tags=tags.for_reply(state, ranked),
        choices=_safe_choices(state, widen=count == 0), ranked=ranked, candidates=count, outcome=effective,
        model_written=model_written, grounding_problems=problems,
    )


def _done(state: DialogueState, conversation_id: str) -> tuple[DialogueState, ConverseReply]:
    return state, ConverseReply(
        language=state.language,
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
            language=state.language,
            conversation_id=conversation_id, step="area", text=TEXTS["question_area"][state.language],
            tags=tags.for_reply(state, []), choices=_safe_choices(state), outcome="question", model_written=False,
        )
    buttons = _safe_choices(state)
    if not buttons:
        return state, _question(state, conversation_id, "none_found", widen=True)
    return state, ConverseReply(
        language=state.language,
        conversation_id=conversation_id, step=state.step, text=TEXTS[_QUESTIONS[state.step]][state.language],
        tags=tags.for_reply(state, []), choices=buttons, outcome="question", model_written=False,
    )


def _with_language(state: DialogueState, language: str | None) -> DialogueState:
    """The state carrying the screen locale; `None` keeps the stored one."""
    if language is None:
        return state
    return state.model_copy(update={"language": language, "script": "arabic" if language == "ar" else "latin"})


def _cleared(state: DialogueState) -> DialogueState:
    """The state without a pending term."""
    if state.pending_term is None and state.pending_step is None:
        return state
    return state.model_copy(update={"pending_term": None, "pending_step": None})


def _pending_after_miss(state: DialogueState, text: str, source: Source) -> DialogueState:
    """The state after typed text that matched no button: it holds the captured term, if the capture accepts it.

    Spoken turns never hold a term; a capture failure holds nothing.
    """
    if source != "typed" or state.step not in ("governorate", "zone"):
        return _cleared(state)
    try:
        term = learning.capture_term(text)
    except Exception as exc:
        log.warning("term capture failed: %s", type(exc).__name__)
        term = None
    if term is None:
        return _cleared(state)
    return state.model_copy(update={"pending_term": term, "pending_step": state.step})


def _record_pair(state: DialogueState, picked, conversation_id: str) -> None:
    """The pair (pending term, clicked button) goes to the learning module; a failure changes nothing here."""
    concept = ConceptRef.from_choice_key(picked.key)
    if state.pending_term is None or state.pending_step != state.step or concept is None:
        return
    reference = hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()[:CONVERSATION_REF_CHARS]
    try:
        learning.record_evidence(state.pending_term, concept, reference)
    except Exception as exc:
        log.warning("evidence not recorded: %s", type(exc).__name__)


def _decide_port():
    """The decision port of the router (the inference module's); tests replace it by a scripted one."""
    return inference.decide


def _generate_port():
    """The generation port of the answer lead (the inference module's); tests replace it by a scripted one."""
    return inference.generate


def _out_of_scope(state: DialogueState, conversation_id: str) -> ConverseReply:
    return ConverseReply(
        language=state.language, conversation_id=conversation_id, step=state.step,
        text=FREE_TEXTS["out_of_scope"][state.language], tags=tags.for_reply(state, []),
        choices=_safe_choices(state), outcome="out_of_scope", model_written=False,
    )


def _restate(state: DialogueState, conversation_id: str, request_text: str, source: Source,
             area_unclear: bool) -> tuple[DialogueState, ConverseReply]:
    """Nothing understood: the old restate, keeping the learning capture of an unknown term."""
    state = _pending_after_miss(state, request_text, source)
    return state, _question(state, conversation_id, "restate", area_unclear=area_unclear or state.step == "area")


def _find_land(intent: route_free_text.RoutedIntent, state: DialogueState,
               conversation_id: str) -> tuple[DialogueState, ConverseReply]:
    """Entry of the guided ranking from a sentence: the slots complete the state, `rank_lots` ranks (#30)."""
    if intent.area_unclear:
        return state, _question(state, conversation_id, "restate", area_unclear=True)
    governorate = intent.governorate_id if intent.governorate_id is not None else state.governorate_id
    # a sentence that names a governorate asks about all of it: the stored zone stays only when no place is named
    zone = intent.zone_code if intent.zone_code is not None else (
        state.zone_code if intent.governorate_id is None else None)
    area = intent.area_m2 if intent.area_m2 is not None else state.requested_area
    moved = state.model_copy(update={
        "governorate_id": governorate, "zone_code": zone, "requested_area": area, "shown_lot_ids": (),
        "chosen_lot_ids": (), "last_route": "find_land", "focus_lot_id": None})
    if governorate is None and zone is None:
        moved = moved.model_copy(update={"step": "governorate"})
        return moved, _with_text(_question(moved, conversation_id, "question"), FREE_TEXTS["need_governorate"])
    if area is None:
        moved = moved.model_copy(update={"step": "zone" if zone is None else "area"})
        return _advance(moved, conversation_id)
    return _advance(moved.model_copy(update={"step": "ranked"}), conversation_id)


def _with_text(reply: ConverseReply, texts: dict[str, str]) -> ConverseReply:
    return reply.model_copy(update={"text": texts[reply.language]})


def _free_text(request: ConverseRequest, text: str, state: DialogueState, conversation_id: str,
               source: Source) -> tuple[DialogueState, ConverseReply]:
    """A typed sentence at any step: routed by code (and, for what no rule places, by a closed model choice)."""
    intent = route_free_text.route_free_text(text, state, original=request.text, decide=_decide_port())
    if intent.route == "restate":
        return _restate(state, conversation_id, request.text or "", source, intent.area_unclear)
    state = _cleared(state)
    if intent.route == "out_of_scope":
        return state, _out_of_scope(state, conversation_id)
    if intent.route == "find_land":
        moved, reply = _find_land(intent, state, conversation_id)
        return moved, reply.model_copy(update={"route": "find_land"})
    return _answered(intent, text, state, conversation_id)


def _answered(intent: route_free_text.RoutedIntent, text: str, state: DialogueState,
              conversation_id: str) -> tuple[DialogueState, ConverseReply]:
    """The tool route of a sentence: the code answer, its citations and tags, the route kept in the state."""
    question = intent.text or text
    answer = answers.build_answer(intent, state, text)
    if answer.outcome == "fallback":
        return state, _unavailable(state, conversation_id)
    moved = state.model_copy(update={
        "last_route": answer.route,
        "focus_lot_id": answer.focus_lot_id if answer.focus_lot_id is not None else state.focus_lot_id,
        "chosen_lot_ids": (answer.chosen_lot_ids if answer.chosen_lot_ids is not None
                           else state.chosen_lot_ids)})
    final, written, problems = answer.text, False, []
    lead = draft_answer.draft_lead(answer, question, moved.language, _generate_port())
    if lead is not None:
        checked, written, problems = gate.checked_text(lead, "", answer.facts, answer.citations, moved.language)
        final = f"{checked}\n\n{answer.text}" if written else answer.text
    return moved, ConverseReply(
        language=moved.language, conversation_id=conversation_id, step=moved.step, text=final,
        tags=tags.for_answer(moved, answer.lot_ids, answer.study_lot_id), choices=_safe_choices(moved),
        outcome=answer.outcome, model_written=written, grounding_problems=problems,
        citations=list(answer.citations), route=answer.route,
    )


def _turn(request: ConverseRequest, state: DialogueState, conversation_id: str,
          source: Source = "typed") -> tuple[DialogueState, ConverseReply]:
    """One turn of the flow.

    `request.language` is the screen locale: when it is set, it is written into the state before the turn, so the
    reply text follows the labels on the screen. Typed-text detection still converts Arabizi digits for parsing but
    does not change the language in that case. `None` keeps the stored or detected one.

    At the governorate and zone steps typed text is matched exactly to a button (`match.typed_choice`). Text that
    matches nothing and passes the learning capture is held as the pending term; a click at the same step then
    records the pair. A spoken turn never holds a term and never records evidence.
    """
    if source == "speech":
        state = _cleared(state)
    state = _with_language(state, request.language)
    state = flow.settle(state, sectors_offered=choices.sectors_offered())
    if request.text is not None:
        reply_language, script, text = _language_of(request.text)
        if request.language is None and reply_language is not None and script is not None:
            state = state.model_copy(update={"language": reply_language, "script": script})
        if state.step == "area":
            area = parse.read_area(text)
            if isinstance(area, int):
                return _advance(_cleared(flow.next_state(state, area=area)), conversation_id)
        elif state.step in ("governorate", "zone"):
            found = match.typed_choice(request.text, _safe_choices(state), learning.published_synonyms)
            if isinstance(found, match.Ambiguous):
                return _cleared(state), _question(_cleared(state), conversation_id, "restate")
            if found is not None:
                try:
                    return _advance(_cleared(flow.next_state(state, choice=found)), conversation_id)
                except flow.TransitionRefused:
                    state = _cleared(state)
        return _free_text(request, text, state, conversation_id, source)
    offered = _safe_choices(state)
    picked = next((option for option in offered if option.key == request.choice), None)
    if picked is None:
        return state, _question(state, conversation_id, "restate")
    try:
        moved = flow.next_state(state, choice=picked, sectors_offered=choices.sectors_offered())
    except flow.TransitionRefused:
        return state, _question(state, conversation_id, "restate")
    if source == "typed":
        _record_pair(state, picked, conversation_id)
    return _advance(_cleared(moved), conversation_id)


def resume(request: ResumeRequest) -> ConverseReply:
    """The current step of a kept conversation, redrawn by code; never calls the model, never raises."""
    state, conversation_id = memory.begin(request.device_id, request.conversation_id)
    state = _with_language(state, request.language)
    state = flow.settle(state, sectors_offered=choices.sectors_offered())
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


def converse(request: ConverseRequest, *, source: Source = "typed") -> ConverseReply:
    """One turn; a model, tool or store failure gives a code-written reply, never an exception."""
    state, conversation_id = memory.begin(request.device_id, request.conversation_id)
    before = state
    try:
        state, reply = _turn(request, state, conversation_id, source)
    except Exception as exc:
        log.warning("turn failed: %s", type(exc).__name__)
        state, reply = DialogueState(language=state.language, script=state.script), _unavailable(state,
                                                                                               conversation_id)
    memory.save(request.device_id, reply.conversation_id, state)
    insight_events.publish_turn(before, state, reply, request.channel)  # after the save: a publishing failure cannot lose the state
    log.info("turn step=%s outcome=%s cards=%s model=%s", reply.step, reply.outcome, len(reply.ranked),
             reply.model_written)
    return reply
