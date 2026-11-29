"""Routes `find_land` and `guided_choice`: an adapter onto the guided flow of `dalila_conversation`.

The guided flow does its own slot filling, ranking, wording and grounding gate; its reply is passed through, with one
exception: people read AFI's lot numbers, never database ids. The ranked table and the lot buttons show each lot's
number (from `dalila_tools.lot_sheet`, read only; with the zone when two shown lots share a number), button keys and
values keep the database id, and a guided text that writes a shown lot's database id is replaced by a code text.
This file also builds the guided request and restarts a finished search before a new one.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import get_args

from pydantic import BaseModel

from modules.dalila_assistant.models import Focus, RouteName, TableBlock
from modules.dalila_assistant.routes import place_fields as pf
from modules.dalila_assistant.routes.base import (
    AssistantState, RouteCall, RouteContext, RouteDefinition, RouteResult)
from modules.dalila_conversation import contract as conversation
from modules.dalila_conversation.contract import (
    RESTART_KEY, ChoiceOption, ConverseReply, ConverseRequest, Lang, RankedLotView)
from modules.dalila_tools import contract as tools
from modules.dalila_tools.contract import LotFacts

LANGS: tuple[Lang, ...] = get_args(Lang)
FINISHED_STEPS = ("ranked", "done")   # a new search from these steps restarts the guided flow first

COLUMNS: dict[Lang, list[str]] = {
    "fr": ["Rang", "Lot", "Zone", "Surface", "Score"],
    "ar": ["الترتيب", "القطعة", "المنطقة", "المساحة", "النقاط"],
    "en": ["Rank", "Lot", "Zone", "Area", "Score"],
    "de": ["Rang", "Grundstück", "Zone", "Fläche", "Punktzahl"],
    "tr": ["Sıra", "Parsel", "Bölge", "Alan", "Puan"],
}
UNKNOWN_AREA: dict[Lang, str] = {
    "fr": "surface non renseignée",
    "ar": "المساحة غير محددة",
    "en": "area not given",
    "de": "Fläche nicht angegeben",
    "tr": "alan belirtilmemiş",
}
UNKNOWN_ZONE: dict[Lang, str] = {
    "fr": "zone non renseignée",
    "ar": "المنطقة غير محددة",
    "en": "zone not given",
    "de": "Zone nicht angegeben",
    "tr": "bölge belirtilmemiş",
}
# the guided introduction written by code, used when the guided text writes a database lot id
RANKED_TEXT: dict[Lang, str] = {
    "fr": "Voici les lots les plus proches de votre demande, calculés par le code.",
    "ar": "هذه هي القطع الأقرب إلى طلبكم، محسوبة آليا.",
    "en": "Here are the lots closest to your request, computed by the code.",
    "de": "Hier sind die Grundstücke, die Ihrer Anfrage am nächsten kommen, vom Code berechnet.",
    "tr": "İşte isteğinize en yakın parseller, kod tarafından hesaplandı.",
}
LOT_KEY_PREFIX = "lot:"
UNAVAILABLE_TEXT: dict[Lang, str] = {
    "fr": "La recherche guidée de terrain est indisponible pour le moment. Réessayez dans un instant.",
    "ar": "البحث الموجَّه عن الأراضي غير متاح حاليًا. أعد المحاولة بعد قليل.",
    "en": "The guided land search is unavailable right now. Please try again in a moment.",
    "de": "Die geführte Grundstückssuche ist gerade nicht verfügbar. Bitte versuchen Sie es gleich noch einmal.",
    "tr": "Rehberli arazi araması şu anda kullanılamıyor. Lütfen birazdan tekrar deneyin.",
}


def _number(value: Decimal) -> str:
    """A score as written by code: no exponent, no trailing zeros."""
    return format(value.normalize(), "f")


def _zone_name(lot: RankedLotView, language: Lang) -> str:
    preferred = lot.zone_name_ar if language == "ar" else lot.zone_name_fr
    fallback = lot.zone_name_fr if language == "ar" else lot.zone_name_ar
    return preferred or fallback or UNKNOWN_ZONE[language]


LotFactsById = dict[int, LotFacts | None]


def lot_facts_of(lot_ids: list[int]) -> LotFactsById:
    """Each lot's facts from `dalila_tools.lot_sheet` (read only); None when the lot cannot be read."""
    found: LotFactsById = {}
    for lot_id in dict.fromkeys(lot_ids):
        try:
            found[lot_id] = tools.lot_sheet(lot_id=lot_id).lot
        except Exception:   # noqa: BLE001 - an unreadable lot shows no number, never its database id
            found[lot_id] = None
    return found


def _ambiguous(facts: LotFactsById) -> bool:
    """True when two shown lots share a lot number (then the zone is written next to it)."""
    keys = [pf.lot_number_key(f.lot_number) for f in facts.values() if f is not None and f.lot_number]
    return len(set(keys)) < len(keys)


def lot_number_cell(facts: LotFacts | None, language: Lang) -> str:
    """The lot cell: AFI's lot number (masked or missing labels from `place_fields`); never the database id."""
    if facts is None:
        return pf.LABELS["lot_number_unavailable"][language]
    return pf.lot_display(pf.lot_of(facts), language)


def lot_button_label(facts: LotFacts | None, language: Lang, *, with_zone: bool) -> str:
    if facts is None:
        word = pf.LABELS["lot_number_of"][language].format(number="").strip()
        return f"{word} ({pf.LABELS['lot_number_unavailable'][language]})"
    return pf.lot_label(facts, language, with_zone=with_zone)


def ranked_table(ranked: list[RankedLotView], language: Lang, facts: LotFactsById | None = None) -> TableBlock | None:
    """One row per ranked lot, in the guided order; every cell formatted by code. No lots gives no table.

    The lot cell is AFI's lot number; the table's zone column tells two equal numbers apart."""
    if not ranked:
        return None
    facts = facts if facts is not None else lot_facts_of([lot.lot_id for lot in ranked])
    rows = [[str(lot.rank), lot_number_cell(facts.get(lot.lot_id), language), _zone_name(lot, language),
             f"{lot.area} m²" if lot.area is not None else UNKNOWN_AREA[language],
             f"{_number(lot.score)} / {_number(lot.max_score)}"] for lot in ranked]
    return TableBlock(columns=list(COLUMNS[language]), rows=rows)


def relabel_lot_choices(choices: list[ChoiceOption], facts: LotFactsById) -> list[ChoiceOption]:
    """Lot buttons labelled with AFI's lot number in every language; the key and value keep the database id."""
    with_zone = _ambiguous(facts)
    relabelled = []
    for choice in choices:
        if choice.key.startswith(LOT_KEY_PREFIX) and choice.value is not None:
            item = facts.get(choice.value)
            choice = ChoiceOption(key=choice.key, value=choice.value,
                                  labels={lang: lot_button_label(item, lang, with_zone=with_zone)
                                          for lang in choice.labels})
        relabelled.append(choice)
    return relabelled


def writes_a_database_id(text: str, facts: LotFactsById) -> bool:
    """True when the text holds, as a whole number, the database id of a shown lot whose number differs from it."""
    hidden = {lot_id for lot_id, item in facts.items()
              if item is None or item.lot_number is None or pf.lot_number_key(item.lot_number) != str(lot_id)}
    return any(int(found) in hidden for found in re.findall(r"\d+", text))


def person_facing(reply: ConverseReply) -> tuple[ConverseReply, LotFactsById]:
    """The guided reply as a person may read it: lot numbers on the buttons, no database id in the text."""
    shown = [lot.lot_id for lot in reply.ranked]
    shown += [c.value for c in reply.choices if c.key.startswith(LOT_KEY_PREFIX) and c.value is not None]
    if not shown:
        return reply, {}
    facts = lot_facts_of(shown)
    update: dict = {"choices": relabel_lot_choices(reply.choices, facts)}
    if writes_a_database_id(reply.text, facts):
        update.update(text=RANKED_TEXT.get(reply.language, RANKED_TEXT["fr"]), model_written=False)
    return reply.model_copy(update=update), facts


def _send(ctx: RouteContext, conversation_id: str | None, *, text: str | None = None,
          choice: str | None = None) -> ConverseReply:
    return conversation.converse(ConverseRequest(device_id=ctx.device_id, conversation_id=conversation_id, text=text,
                                                 choice=choice, language=ctx.language, channel=ctx.channel))


def _unavailable() -> RouteResult:
    return RouteResult(outcome="unavailable", code_text=dict(UNAVAILABLE_TEXT))


def run_guided(call: RouteCall, ctx: RouteContext) -> RouteResult:
    """One guided turn. `find_land` sends `call.query` as text; `guided_choice` sends `call.query` as the button key."""
    state = ctx.state
    conversation_id = state.guided_conversation_id
    try:
        if call.route == "guided_choice":
            reply = _send(ctx, conversation_id, choice=call.query)
        else:
            if conversation_id is not None and state.guided_step in FINISHED_STEPS:
                conversation_id = _send(ctx, conversation_id, choice=RESTART_KEY).conversation_id
            reply = _send(ctx, conversation_id, text=call.query)
    except Exception:   # noqa: BLE001 - the guided flow, its store or a bad request: the code text answers
        return _unavailable()
    reply, facts = person_facing(reply)
    table = ranked_table(reply.ranked, ctx.language, facts)
    return RouteResult(
        output=reply, outcome="guided", blocks=[table] if table is not None else [],
        code_text={language: reply.text for language in LANGS},
        focus=Focus(lot_ids=[lot.lot_id for lot in reply.ranked]),
        guided=reply, simulated=reply.simulated, model_words=False)


def updated_state(state: AssistantState, result: RouteResult) -> AssistantState:
    """The state after a guided turn: the guided id and step, and the listed lots when the flow ranked some.

    A guided turn back at an earlier step (a restart, a new search) clears the listed lots and the cursor; a turn
    without a guided reply (unavailable) leaves the state as it was.
    """
    reply = result.guided
    if reply is None:
        return state
    fields: dict = {"guided_conversation_id": reply.conversation_id, "guided_step": reply.step}
    if reply.ranked:
        ids = tuple(lot.lot_id for lot in reply.ranked)
        fields.update(listed_lot_ids=ids, focus_lot_ids=ids, cursor=None)
    elif reply.step not in FINISHED_STEPS:
        fields.update(listed_lot_ids=(), cursor=None)
    return state.model_copy(update=fields)


@dataclass(frozen=True)
class GuidedRoute:
    name: RouteName
    description_fr: str
    prompt_hint: dict[Lang, str]
    output_model: type[BaseModel] | None = ConverseReply
    opaque_fields: frozenset[str] = field(default_factory=frozenset)
    model_words: bool = False

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult:
        return run_guided(call, ctx)


FIND_LAND = GuidedRoute(
    name="find_land",
    description_fr="Chercher un terrain ou un lot : gouvernorat, zone, surface souhaitée, lots classés.",
    prompt_hint={
        "fr": "Recherche guidée d'un terrain.",
        "ar": "بحث موجَّه عن قطعة أرض.",
        "en": "Guided land search.",
        "de": "Geführte Grundstückssuche.",
        "tr": "Rehberli arazi araması.",
    })
GUIDED_CHOICE = GuidedRoute(
    name="guided_choice",
    description_fr="Un bouton de la recherche guidée a été choisi.",
    prompt_hint={
        "fr": "Choix d'un bouton de la recherche guidée.",
        "ar": "اختيار زر من البحث الموجَّه.",
        "en": "A guided search button was chosen.",
        "de": "Eine Schaltfläche der geführten Suche wurde gewählt.",
        "tr": "Rehberli aramada bir düğme seçildi.",
    })

DEFINITIONS: dict[RouteName, RouteDefinition] = {"find_land": FIND_LAND, "guided_choice": GUIDED_CHOICE}
