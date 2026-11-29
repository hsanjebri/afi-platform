"""Conversation memory of the briefing: what a follow-up question inherits, and what the next turn may remember.

The stored references are tender, route and duration, and they are only ever what an executed tool call used and a
person or the code cued: a number the question holds as an amount, a bare number or an article is never a
reference. A reference reaches the agent only as a masked digit suffix, and the binding guard refuses any executed
call that bound something else than a cued number or that suffix. This module never calls a model.
"""
import re
from collections.abc import Callable
from typing import get_args

from modules.agent.contract import AgentReply, Fact
from modules.proc_assistant import briefing, languages
from modules.proc_assistant.contract import BriefingReply, BriefingRequest, BriefingTopic
from modules.proc_conversation import contract as conversation
from modules.proc_conversation.contract import ConversationState, Named

MAX_QUESTION_CHARS = 4000
_TOPICS = frozenset(get_args(BriefingTopic))
_NUMBER_PARAMS = {"tender": "tender", "evaluation_max_days": "days"}  # tool parameter -> kind of cue and suffix
_EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_DISPLAY = re.compile(r"^[0-9]{1,4}$")

NUMBER_UNCLEAR = {
    "fr": "Précisez de quoi il s'agit, par exemple « le marché 15 » ou « 20 jours ».",
    "ar": "وضّح المقصود، مثلا « الصفقة 15 » أو « 20 يوما ».",
    "en": "Say what you mean, for example \"tender 15\" or \"20 days\".",
}


def _int_of_display(display: str) -> int | None:
    """The integer a fact displays (Eastern digits mapped, trailing `.,:;` stripped), else None."""
    text = display.translate(_EASTERN_DIGITS).strip().rstrip(".,:;")
    return int(text) if _DISPLAY.fullmatch(text) else None


def _assisted(cues: conversation.Cues) -> bool:
    return cues.tender_anaphora or cues.article_anaphora or cues.correction or cues.continuation


def _agent_language(language: str | None) -> str:
    return {None: "fr", "fr": "fr", "en": "en"}.get(language, "ar")


def _ask_reply(key: str, question: str, language: str | None, conversation_id: str) -> BriefingReply:
    resolved = languages.resolve(question or None, language)
    text = NUMBER_UNCLEAR if key == "number_unclear" else briefing.TEXTS[key]
    return BriefingReply(text=text[resolved.agent_language], outcome="needs_input", language=resolved.reply_language,
                         route=None, model_written=False, conversation_id=conversation_id)


def _suffix_kind(topic: str | None, res: conversation.Resolution) -> str | None:
    """The one number a turn may inherit, chosen by the effective topic."""
    if topic == "what_if":
        return "days" if "evaluation_max_days" in res.inherited else None
    if topic in (None, "tender", "save_tender"):
        return "tender" if "tender" in res.inherited else None
    return None


def _suffix_value(kind: str | None, res: conversation.Resolution) -> int | None:
    if kind is None or res.references is None:
        return None
    return res.references.tender if kind == "tender" else res.references.evaluation_max_days


def _with_suffix(request: BriefingRequest, topic: str | None, language: str | None, digits: str | None
                 ) -> tuple[BriefingRequest, bool]:
    """The request the agent receives (the stored route when the person named none, the digit suffix) and whether
    the suffix was appended."""
    update: dict = {"topic": topic, "language": language}
    appended = False
    if digits is not None:
        base = request.question
        if base is None and topic is not None:
            base = briefing.TOPIC_QUESTIONS[topic][_agent_language(language)]
        if base is not None and len(base) + len(digits) + 3 <= MAX_QUESTION_CHARS:
            update["question"] = f"{base} ({digits})"
            appended = True
    return request.model_copy(update=update), appended


def _bound(reply: AgentReply) -> list[tuple[str, Fact | None]]:
    """(parameter, fact) of every non-context argument of every executed call."""
    by_token = {fact.token: fact for fact in reply.facts}
    found: list[tuple[str, Fact | None]] = []
    for call in reply.tool_calls:
        if call.ok:
            found += [(name, by_token.get(token)) for name, token in call.arguments.items() if token != "context"]
    return found


def converse(request: BriefingRequest, actor_id: str, ask: Callable[..., BriefingReply]) -> BriefingReply:
    turn = conversation.begin("briefing", actor_id, request.conversation_id)
    state, cid = turn.state, turn.conversation_id
    question = request.question or ""
    cues = conversation.read_cues(question)
    named = Named(tenders=cues.tenders, lot=cues.lot, days=cues.days, language=request.language or cues.language,
                  format=request.format or cues.format)
    res = conversation.resolve(state, cues, named)
    language = res.references.language if res.references is not None else request.language
    # effective format: explicit request field wins, then cues, then inherited from state (#156)
    # "standard" is a reset: it clears the format for this turn and the state (no re-render as a table)
    fmt = request.format or cues.format or (res.references.format if res.references is not None else None)
    if fmt == "standard":
        fmt = None

    def save(new_state: ConversationState) -> None:
        if res.valid:
            conversation.save("briefing", actor_id, cid, new_state)

    # ask at once, without the agent, the state unchanged
    if res.missing_tender:
        save(state)
        return _ask_reply("needs_input", question, language, cid)
    if res.unclear_number or (_assisted(cues) and cues.has_amount):
        save(state)
        return _ask_reply("number_unclear", question, language, cid)

    topic = request.topic or (state.topic if res.reuse_route else None)
    kind = _suffix_kind(topic, res)
    value = _suffix_value(kind, res)
    if value is not None and conversation.mentions(question, value):
        kind, value = None, None  # the question already holds this number: it binds only with its own cue
    digits = None if value is None else str(value)
    effective, appended = _with_suffix(request, topic, language, digits)
    # propagate the resolved format to _ask via the request field (#156)
    if fmt != effective.format:
        effective = effective.model_copy(update={"format": fmt})
    if not appended:
        kind = None

    captured: list[AgentReply] = []
    reply = ask(effective, on_reply=captured.append)
    agent_reply = captured[-1] if captured else None

    suffix_token = None
    if agent_reply is not None and kind is not None:
        suffix_token = next((f.token for f in agent_reply.facts if f.source == "user" and f.display == digits), None)

    def cued(param: str, used: int) -> bool:
        pool = cues.tenders if _NUMBER_PARAMS[param] == "tender" else cues.days
        return used in pool and not conversation.is_amount(question, used)

    def from_suffix(param: str, fact: Fact | None) -> bool:
        return fact is not None and fact.token == suffix_token and kind == _NUMBER_PARAMS[param]

    def used_value(param: str) -> tuple[bool, int | None, Fact | None]:
        for name, fact in _bound(agent_reply) if agent_reply is not None else []:
            if name == param:
                return True, (_int_of_display(fact.display) if fact is not None else None), fact
        return False, None, None

    # binding guard: memory-assisted turns only
    if agent_reply is not None and _assisted(cues):
        for name, fact in _bound(agent_reply):
            used = _int_of_display(fact.display) if fact is not None else None
            if name not in _NUMBER_PARAMS or used is None or not (cued(name, used) or from_suffix(name, fact)):
                save(state)
                refused = _ask_reply("number_unclear", question, language, cid)
                refused.trace = agent_reply.trace
                return refused

    # provable references
    new = state.model_dump()
    new["language"] = language
    new["format"] = fmt  # persist the effective format so "maintenant en version courte" re-renders (#156)
    if reply.outcome in ("answered", "code_answer") and agent_reply is not None:
        if reply.route in _TOPICS:
            new["topic"] = reply.route
        param = {"tender": "tender", "save_tender": "tender", "what_if": "evaluation_max_days"}.get(reply.route or "")
        if param is not None:
            bound, used, fact = used_value(param)
            if bound:
                if used is not None and (cued(param, used) or from_suffix(param, fact)):
                    new[param] = used
                elif used is not None and conversation.is_amount(question, used):
                    new = state.model_dump()  # an amount run: the whole state is left unchanged
                else:
                    new[param] = None
                if param == "tender" and new[param] != state.tender:
                    new["lot"] = None
    if new.get("tender") is None:
        new["lot"] = None
    save(ConversationState(**{key: val for key, val in new.items() if val is not None}))
    return reply.model_copy(update={"conversation_id": cid, "format": reply.format or fmt})
