"""dalila_assistant service: one free-text turn, from the visitor's words to a checked reply.

Order of a turn (each step is code unless named):
1. memory: the stored codes of this device and conversation, or a fresh state and a new id;
2. protection: personal data is removed; only the redacted text is used from here on. A guard failure ends the
   turn `unavailable`, and no model is called;
3. language: the reply language, its script and the grounding language, by code;
4. scope: an off-topic question gets the code-written refusal and the guided shortcut, with no model call;
5. route: the code router first; only when it is uncertain does the model pick among closed options
   (`spec.choose_route`). « Hors sujet » gives the refusal; no pick gives a code-written « please rephrase » with the guided shortcut;
6. references against the memory (« le suivant », « ce lot »), then the route's one read-only tool;
7. words: only a `model_words` route with a `code_answer` is worded by the model, and the draft is sent only when
   `gate.gate_problems` is empty. An Arabizi reply is drafted and gated in Arabic, then rewritten in Arabizi;
8. the state (codes only) is saved, and the footer says that a person at AFI decides.

Any failure answers `unavailable` with a code text; the visitor never sees a stack trace.
"""
import logging
import secrets

from modules.agent import contract as agent
from modules.agent.contract import AgentRequest
from modules.dalila_assistant import (
    gate, languages, memory, place_names, references, routes, routing, safety, scope, spec)
from modules.dalila_assistant.models import (
    AssistantReply, AssistantRequest, ItemBlock, Outcome, RouteName, Script)
from modules.dalila_assistant.routes import find_land
from modules.dalila_assistant.routes.base import (
    MAX_OFFERED_CHOICES, AssistantState, OfferedChoice, RouteCall, RouteContext, RouteDefinition, RouteResult)
from modules.dalila_conversation import contract as conversation
from modules.dalila_conversation.contract import LANGUAGES, RESTART_KEY, ChoiceOption, Lang
from modules.dalila_tools.contract import TOOL_LEVEL

log = logging.getLogger("dalila_assistant")

# R8: nothing is booked or sent; a person at AFI decides. Added once, as the last block, on an answer.
FOOTER: dict[Lang, str] = {
    "fr": "Une personne de l'AFI décide ; rien n'est réservé.",
    "ar": "يتّخذ القرار شخص من الوكالة العقارية الصناعية؛ لا يتمّ حجز أيّ شيء.",
    "en": "A person at AFI decides; nothing is reserved.",
    "de": "Eine Person der AFI entscheidet; nichts wird reserviert.",
    "tr": "Kararı AFI'den bir kişi verir; hiçbir şey rezerve edilmez.",
}
REPHRASE: dict[Lang, str] = {
    "fr": "Je n'ai pas bien compris votre question. Reformulez-la, par exemple en nommant une zone, un lot ou une "
          "activité, ou lancez la recherche guidée de terrain.",
    "ar": "لم أفهم سؤالكم جيدًا. أعيدوا صياغته، مثلًا بذكر منطقة أو قطعة أو نشاط، أو ابدأوا البحث الموجّه عن أرض.",
    "en": "I did not quite understand your question. Rephrase it, for example by naming a zone, a lot or an "
          "activity, or start the guided land search.",
    "de": "Ich habe Ihre Frage nicht ganz verstanden. Formulieren Sie sie neu, zum Beispiel mit einer Zone, einem "
          "Grundstück oder einer Tätigkeit, oder starten Sie die geführte Grundstückssuche.",
    "tr": "Sorunuzu tam anlayamadım. Örneğin bir bölge, arsa veya faaliyet adı vererek yeniden yazın ya da "
          "rehberli arsa aramasını başlatın.",
}
UNAVAILABLE: dict[Lang, str] = {
    "fr": "Dalila ne peut pas répondre pour le moment. Réessayez dans un instant.",
    "ar": "لا تستطيع دليلة الإجابة في الوقت الحالي. أعيدوا المحاولة بعد لحظات.",
    "en": "Dalila cannot answer right now. Please try again in a moment.",
    "de": "Dalila kann gerade nicht antworten. Bitte versuchen Sie es gleich noch einmal.",
    "tr": "Dalila şu anda yanıt veremiyor. Lütfen birazdan tekrar deneyin.",
}
# The guided shortcuts: both restart the guided flow (governorate, then zone, then area).
FIND_LAND_LABELS: dict[Lang, str] = {
    "fr": "Trouver un terrain", "ar": "إيجاد قطعة أرض", "en": "Find land", "de": "Grundstück finden",
    "tr": "Arsa bul",
}
ZONE_LABELS: dict[Lang, str] = {
    "fr": "Choisir une zone", "ar": "اختيار منطقة", "en": "Choose a zone", "de": "Zone wählen", "tr": "Bölge seç",
}
# Routes whose code text already ends with the « a person at AFI decides » footer on an answer.
FOOTER_IN_ROUTE: frozenset[RouteName] = frozenset({"incentives", "study"})
FOOTER_OUTCOMES: frozenset[Outcome] = frozenset({"answered", "code_answer", "guided", "no_written_source"})
STOPPED_OUTCOMES: frozenset[Outcome] = frozenset({"needs_input", "unavailable"})


def find_land_shortcut() -> ChoiceOption:
    return ChoiceOption(key=RESTART_KEY, labels=dict(FIND_LAND_LABELS), value=None)


def zone_shortcut() -> ChoiceOption:
    return ChoiceOption(key=RESTART_KEY, labels=dict(ZONE_LABELS), value=None)


def zone_choice(zone: place_names.ZoneName) -> ChoiceOption:
    """A button named after one zone, in every language; the key carries the zone code, the label never does."""
    return ChoiceOption(key=f"{place_names.ZONE_CHOICE_PREFIX}{zone.code}", value=zone.code,
                        labels={lang: place_names.zone_label(zone, lang) for lang in LANGUAGES})


def _script_of(language: Lang) -> Script:
    return "arabic" if language == "ar" else "latin"


def _code_reply(conversation_id: str, route: RouteName, outcome: Outcome, text: str, language: Lang,
                choices: list[ChoiceOption] | None = None) -> AssistantReply:
    return AssistantReply(conversation_id=conversation_id, route=route, outcome=outcome, text=text,
                          language=language, script=_script_of(language), model_written=False,
                          choices=choices or [])


def ask(request: AssistantRequest) -> AssistantReply:
    """Run one turn; a failure anywhere gives `unavailable` with a code text, never an exception."""
    language: Lang = request.language or "fr"
    conversation_id = secrets.token_hex(16)
    try:
        state, conversation_id = memory.begin(request.device_id, request.conversation_id)
        language = request.language or state.language
        reply, new_state = _turn(request, state, conversation_id)
        new_state = new_state.model_copy(update={"offered_choices": _offered(reply.choices)})
    except Exception as exc:  # noqa: BLE001 - the visitor gets a code text, the log keeps the class only
        log.warning("assistant turn failed: %s", type(exc).__name__)
        return _code_reply(conversation_id, "unclear", "unavailable", UNAVAILABLE[language], language)
    memory.save(request.device_id, conversation_id, new_state)
    return reply


def _offered(choices: list[ChoiceOption]) -> tuple[OfferedChoice, ...]:
    """The buttons of a reply as keys and label strings (system text), bounded; the restart shortcut has its own path."""
    kept = [OfferedChoice(key=choice.key, labels=tuple(dict.fromkeys(choice.labels.values())))
            for choice in choices if choice.key != RESTART_KEY]
    return tuple(kept[:MAX_OFFERED_CHOICES])


def _offered_key(text: str, state: AssistantState) -> str | None:
    """The key of the offered button whose label, in any language, is exactly this text (a widget visitor, or anyone,
    who types a button's label); None when it names none or names two different buttons."""
    typed = place_names.normalize(text).strip()
    if not typed:
        return None
    keys = {choice.key for choice in state.offered_choices
            if any(typed == place_names.normalize(label).strip() for label in choice.labels)}
    return next(iter(keys)) if len(keys) == 1 else None


def forget(device_id: str, conversation_id: str) -> None:
    """Erase the assistant state and, through `dalila_conversation`, the guided state it points to."""
    state, found = memory.begin(device_id, conversation_id)
    if found == conversation_id and state.guided_conversation_id is not None:
        try:
            conversation.forget(device_id, state.guided_conversation_id)
        except Exception as exc:  # noqa: BLE001 - forgetting is best effort; the assistant state still goes
            log.warning("guided forget failed: %s", type(exc).__name__)
    memory.forget(device_id, conversation_id)


def _turn(request: AssistantRequest, state: AssistantState,
          conversation_id: str) -> tuple[AssistantReply, AssistantState]:
    if request.choice is not None and request.choice.startswith(place_names.ZONE_CHOICE_PREFIX):
        return _zone_button_turn(request, state, conversation_id)
    if request.choice is not None:
        language = request.language or state.language
        call = routing.classify("", None, state, request.choice)
        if not isinstance(call, RouteCall):
            raise RuntimeError("a guided button did not route to guided_choice")
        # the guided button key travels in `query`: RouteCall has no choice field
        call = call.model_copy(update={"query": request.choice})
        resolved = languages.Resolved(reply_language=language, script=state.script,
                                      grounding_language=language)
        return _run(request, state, conversation_id, call, resolved, redacted=None)

    try:
        protected = safety.protect(request.text or "")
    except safety.ProtectionUnavailable:
        language = request.language or state.language
        return _code_reply(conversation_id, "unclear", "unavailable", UNAVAILABLE[language], language), state
    redacted = protected.text
    resolved = languages.resolve(redacted, request.language)
    language = resolved.reply_language
    turn_state = state.model_copy(update={"language": language, "script": resolved.script})

    typed_key = _offered_key(redacted, state)
    if typed_key is not None:
        # the visitor typed the label of a button the last reply offered: the turn is that button
        if typed_key.startswith(place_names.ZONE_CHOICE_PREFIX):
            return _zone_button_turn(request.model_copy(update={"text": None, "choice": typed_key,
                                                                "language": language}), turn_state, conversation_id)
        call = RouteCall(route="guided_choice", query=typed_key, zone_code=state.focus_zone_code)
        return _run(request, turn_state, conversation_id, call, resolved, redacted=None)

    if scope.classify(redacted, resolved.arabic_text) == "off_topic":
        reply = _code_reply(conversation_id, "off_topic", "off_topic", scope.REFUSAL[language], language,
                            [find_land_shortcut()])
        return reply, turn_state.model_copy(update={"last_route": "off_topic"})

    routed = _shortcut_call(redacted, state)
    if routed is None:
        routed = routing.classify(redacted, resolved.arabic_text, state, None)
    if routed == "uncertain":
        chosen = spec.choose_route(redacted, language)
        if chosen is None:
            reply = _code_reply(conversation_id, "unclear", "needs_input", REPHRASE[language], language,
                                [find_land_shortcut()])
            return reply, turn_state.model_copy(update={"last_route": "unclear"})
        if chosen == "off_topic":
            reply = _code_reply(conversation_id, "off_topic", "off_topic", scope.REFUSAL[language], language,
                                [find_land_shortcut()])
            return reply, turn_state.model_copy(update={"last_route": "off_topic"})
        routed = _call_for(chosen, redacted, resolved.arabic_text, state)
    if isinstance(routed, routing.ZoneQuestion):
        # a governorate with several zones (or none): the zones as buttons, or the guided search
        buttons = [zone_choice(zone) for zone in routed.zones] or [find_land_shortcut()]
        reply = _code_reply(conversation_id, routed.route, routed.outcome, routed.code_text[language], language,
                            buttons)
        return reply, turn_state.model_copy(update={"last_route": routed.route})
    if isinstance(routed, routing.LotQuestion):
        # a typed lot number code cannot map to one lot: ask, with the lot number the visitor typed
        shortcut = [zone_shortcut()] if routed.reason in ("need_zone", "ambiguous_lot") else []
        reply = _code_reply(conversation_id, routed.route, routed.outcome, routed.code_text[language], language,
                            shortcut)
        return reply, turn_state.model_copy(update={"last_route": routed.route})
    return _run(request, turn_state, conversation_id, routed, resolved, redacted=redacted)


def _shortcut_call(text: str, state: AssistantState) -> RouteCall | None:
    """The text of a guided shortcut button (the widget sends the label as a question): it restarts the guided flow,
    or starts it, rather than being read as a question about a zone."""
    typed = place_names.normalize(text).strip()
    for labels in (ZONE_LABELS, FIND_LAND_LABELS):
        for lang, label in labels.items():
            if typed != place_names.normalize(label).strip():
                continue
            if state.guided_conversation_id is not None and state.guided_step not in find_land.FINISHED_STEPS \
                    and state.guided_step is not None:
                return RouteCall(route="guided_choice", query=RESTART_KEY, zone_code=state.focus_zone_code)
            return RouteCall(route="find_land", query=FIND_LAND_LABELS[lang], zone_code=state.focus_zone_code)
    return None


def _zone_button_turn(request: AssistantRequest, state: AssistantState,
                      conversation_id: str) -> tuple[AssistantReply, AssistantState]:
    """A zone button: the question « which lots are in <zone> ? » for that zone; an unknown zone asks again."""
    language = request.language or state.language
    code = request.choice[len(place_names.ZONE_CHOICE_PREFIX):] if request.choice else ""
    zone = place_names.zone_by_code(int(code)) if code.isdigit() else None
    if zone is None:
        reply = _code_reply(conversation_id, "unclear", "needs_input", REPHRASE[language], language,
                            [find_land_shortcut()])
        return reply, state.model_copy(update={"last_route": "unclear"})
    question = place_names.zone_question(place_names.zone_label(zone, language), language)
    call = RouteCall(route="zone_facts", zone_code=zone.code, query=question)
    resolved = languages.Resolved(reply_language=language, script=_script_of(language), grounding_language=language)
    turn_state = state.model_copy(update={"language": language, "script": resolved.script})
    return _run(request, turn_state, conversation_id, call, resolved, redacted=None)


def _call_for(route: RouteName, text: str, arabic_text: str | None,
              state: AssistantState) -> RouteCall | routing.LotQuestion | routing.ZoneQuestion:
    """The parameters of a route the model picked, read by the same code as the router's (one zone mapping)."""
    numbers = routing.lot_numbers(text) or (routing.lot_numbers(arabic_text) if arabic_text else ())
    named = routing.zone_named(text, arabic_text, route) if route in routing.ZONE_ROUTES or numbers else None
    if isinstance(named, routing.ZoneQuestion):
        return named
    zone = named if route in routing.ZONE_ROUTES and named is not None else state.focus_zone_code
    lots: tuple[int, ...] = ()
    if numbers:
        found = routing.lots_for(numbers, named, state, route)
        if isinstance(found, routing.LotQuestion):
            return found
        lots = found
    return RouteCall(route=route, zone_code=zone, lot_ids=lots, query=text,
                     features_text=text if route == "equipment" else None)


def _missing_zone(call: RouteCall, result: RouteResult) -> bool:
    if result.outcome != "needs_input":
        return False
    if getattr(result.output, "reason", None) == "no_zone":
        return True
    return call.route == "activity" and call.zone_code is None


def _run(request: AssistantRequest, state: AssistantState, conversation_id: str, call: RouteCall,
         resolved: languages.Resolved, *, redacted: str | None) -> tuple[AssistantReply, AssistantState]:
    language = resolved.reply_language
    resolution = references.resolve(call, state)
    if resolution.call is None:
        reason = resolution.needs_input
        assert reason is not None
        shortcut = [find_land_shortcut()] if reason in ("no_listed_lots", "no_next_lot") else []
        reply = _code_reply(conversation_id, call.route, "needs_input",
                            references.NEEDS_INPUT_TEXT[reason][language], language, shortcut)
        return reply, state.model_copy(update={"last_route": call.route})
    call = resolution.call   # references already moved the cursor: it is stored as is, never moved again
    definition = routes.definition(call.route)
    ctx = RouteContext(state=state, language=language, script=resolved.script, device_id=request.device_id,
                       channel=request.channel)
    result = definition.run(call, ctx)

    if result.guided is not None:
        return _guided_reply(conversation_id, call, result, state)

    text, outcome, script = result.code_text[language], result.outcome, _script_of(language)
    model_written, problems = False, []
    if definition.model_words and result.model_words and result.outcome == "code_answer" and redacted:
        text, outcome, script, model_written, problems = _worded(definition, result, resolved, redacted)

    blocks = list(result.blocks)
    if outcome in FOOTER_OUTCOMES and not (call.route in FOOTER_IN_ROUTE and outcome == "code_answer"):
        blocks.append(ItemBlock(text=FOOTER[language]))
    choices = [zone_shortcut()] if _missing_zone(call, result) else []
    reply = AssistantReply(
        conversation_id=conversation_id, route=call.route, outcome=outcome, text=text, language=language,
        script=script, model_written=model_written, grounding_problems=problems, blocks=blocks,
        citations=list(result.citations), choices=choices, focus=result.focus, study=result.study,
        simulated=result.simulated)

    fields: dict = {"last_route": call.route}
    if result.outcome not in STOPPED_OUTCOMES:
        fields["cursor"] = resolution.cursor
        if result.focus.zone_code is not None:
            fields["focus_zone_code"] = result.focus.zone_code
        if result.focus.lot_ids:
            fields["focus_lot_ids"] = tuple(result.focus.lot_ids)
    return reply, state.model_copy(update=fields)


def _guided_reply(conversation_id: str, call: RouteCall, result: RouteResult,
                  state: AssistantState) -> tuple[AssistantReply, AssistantState]:
    """The guided flow's reply passed through: its text, its gate, its choices and its ranked lots."""
    guided = result.guided
    assert guided is not None
    blocks = [*result.blocks, ItemBlock(text=FOOTER[guided.language])]
    reply = AssistantReply(
        conversation_id=conversation_id, route=call.route, outcome=result.outcome, text=guided.text,
        language=guided.language, script=_script_of(guided.language), model_written=guided.model_written,
        grounding_problems=list(guided.grounding_problems), blocks=blocks, guided=guided,
        choices=list(guided.choices), focus=result.focus, simulated=guided.simulated)
    new_state = find_land.updated_state(state, result).model_copy(update={"last_route": call.route})
    return reply, new_state


def _worded(definition: RouteDefinition, result: RouteResult, resolved: languages.Resolved,
            redacted: str) -> tuple[str, Outcome, Script, bool, list[str]]:
    """(text, outcome, script, model_written, problems): the checked draft, or the code text with the problems.

    An Arabizi reply is drafted and gated in Arabic letters (the gate reads Arabizi letter-digits as numbers), then
    rewritten in Arabizi by `languages.to_arabizi`, which keeps the Arabic text when any fact would change.
    """
    language = resolved.reply_language
    code_text = result.code_text[language]
    arabizi = resolved.grounding_language == "arabizi"
    grounding = "ar" if arabizi else resolved.grounding_language
    try:
        draft = agent.run(spec.build_spec(definition, result, language, resolved.script),
                          AgentRequest(question=redacted, language=language, level=TOOL_LEVEL))
    except Exception as exc:  # noqa: BLE001 - the code text answers
        log.warning("assistant draft failed: %s", type(exc).__name__)
        return code_text, result.outcome, _script_of(language), False, ["draft_failed"]
    if draft.outcome != "answered":
        return code_text, result.outcome, _script_of(language), False, [f"agent_{draft.outcome}"]
    problems = gate.gate_problems(draft.text, draft, result, grounding)
    if problems:
        return code_text, result.outcome, _script_of(language), False, problems
    if not arabizi:
        return draft.text, "answered", _script_of(language), True, []
    facts = [fact.display for fact in draft.facts if fact.source == "tool"]
    rewritten = languages.to_arabizi(draft.text, facts)
    return rewritten, "answered", "latin" if rewritten != draft.text else "arabic", True, []
