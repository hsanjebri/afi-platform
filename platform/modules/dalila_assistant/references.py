"""References against the conversation's memory: « le suivant », « ce lot », « compare avec le lot 12 ».

Pure code over the stored codes (`AssistantState`); no text is read here. "Next" pages only within the ranked lots
already listed (at most three); past the last, the visitor is asked what they want (`no_next_lot`). A lot route
without a number takes the focus lot, else the listed lot under the cursor. A comparison with one number adds the
focus lot; with fewer than two lots it asks for input.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from modules.dalila_assistant.routes.base import AssistantState, RouteCall
from modules.dalila_conversation.contract import Lang

ReferenceReason = Literal["no_listed_lots", "no_next_lot", "no_focus_lot", "too_few_lots"]

# code texts for the needs-input answers, digit-free, in the five reply languages
NEEDS_INPUT_TEXT: dict[ReferenceReason, dict[Lang, str]] = {
    "no_listed_lots": {
        "fr": "Je n'ai pas encore de liste de lots pour vous. Dites-moi la zone et la surface que vous cherchez.",
        "ar": "ليست لدي بعد قائمة قطع لكم. أخبروني بالمنطقة والمساحة التي تبحثون عنها.",
        "en": "I do not have a list of lots for you yet. Tell me the zone and the area you are looking for.",
        "de": "Ich habe noch keine Liste von Grundstücken für Sie. Nennen Sie mir die Zone und die gesuchte Fläche.",
        "tr": "Henüz sizin için bir arsa listem yok. Aradığınız bölgeyi ve alanı söyleyin.",
    },
    "no_next_lot": {
        "fr": "Il n'y a pas d'autre lot dans la liste proposée. Voulez-vous lancer une nouvelle recherche ?",
        "ar": "لا توجد قطعة أخرى في القائمة المقترحة. هل تريدون بدء بحث جديد؟",
        "en": "There is no other lot in the proposed list. Would you like to start a new search?",
        "de": "Die vorgeschlagene Liste enthält kein weiteres Grundstück. Möchten Sie eine neue Suche starten?",
        "tr": "Önerilen listede başka arsa yok. Yeni bir arama başlatmak ister misiniz?",
    },
    "no_focus_lot": {
        "fr": "De quel lot parlez-vous ? Donnez son numéro, par exemple « lot » suivi du numéro.",
        "ar": "عن أي قطعة تتحدثون؟ اذكروا رقمها، مثلا « القطعة » ثم الرقم.",
        "en": "Which lot do you mean? Give its number, for example « lot » followed by the number.",
        "de": "Welches Grundstück meinen Sie? Nennen Sie seine Nummer, zum Beispiel « Los » und die Nummer.",
        "tr": "Hangi arsayı kastediyorsunuz? Numarasını verin, örneğin « arsa » ve ardından numara.",
    },
    "too_few_lots": {
        "fr": "Pour comparer, j'ai besoin de deux lots au moins. Donnez les numéros des lots à comparer.",
        "ar": "للمقارنة، أحتاج إلى قطعتين على الأقل. اذكروا أرقام القطع التي تريدون مقارنتها.",
        "en": "To compare, I need at least two lots. Give the numbers of the lots to compare.",
        "de": "Für einen Vergleich brauche ich mindestens zwei Grundstücke. Nennen Sie deren Nummern.",
        "tr": "Karşılaştırmak için en az iki arsa gerekir. Karşılaştırılacak arsaların numaralarını verin.",
    },
}


class Resolution(BaseModel):
    """Either the call to run, with the cursor to store after it, or the reason to ask the visitor for input."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    call: RouteCall | None = None
    cursor: int | None = None
    needs_input: ReferenceReason | None = None

    @model_validator(mode="after")
    def _one_of_call_or_reason(self):
        if (self.call is None) == (self.needs_input is None):
            raise ValueError("a resolution holds either a call or a needs-input reason")
        return self


def _current_index(state: AssistantState) -> int:
    """The position the visitor is at in the listed lots: the cursor, else the focus lot, else the first."""
    listed = state.listed_lot_ids
    if state.cursor is not None and 0 <= state.cursor < len(listed):
        return state.cursor
    if state.focus_lot_ids and state.focus_lot_ids[0] in listed:
        return listed.index(state.focus_lot_ids[0])
    return 0


def _this_lot(state: AssistantState) -> int | None:
    """The lot « ce lot » points to: the focus lot, else the listed lot under the cursor."""
    if state.focus_lot_ids:
        return state.focus_lot_ids[0]
    if state.cursor is not None and 0 <= state.cursor < len(state.listed_lot_ids):
        return state.listed_lot_ids[state.cursor]
    return None


def _cursor_for(lot_id: int, state: AssistantState) -> int | None:
    return state.listed_lot_ids.index(lot_id) if lot_id in state.listed_lot_ids else state.cursor


def resolve(call: RouteCall, state: AssistantState) -> Resolution:
    """Fill the lots a reference points to from the memory, or say what is missing."""
    if call.route == "next_lot":
        if not state.listed_lot_ids:
            return Resolution(needs_input="no_listed_lots")
        following = _current_index(state) + 1
        if following >= len(state.listed_lot_ids):
            return Resolution(needs_input="no_next_lot")
        return Resolution(call=call.model_copy(update={"lot_ids": (state.listed_lot_ids[following],)}),
                          cursor=following)
    if call.route == "lot_facts":
        lot = call.lot_ids[0] if call.lot_ids else _this_lot(state)
        if lot is None:
            return Resolution(needs_input="no_focus_lot")
        lots = call.lot_ids or (lot,)
        return Resolution(call=call.model_copy(update={"lot_ids": lots}), cursor=_cursor_for(lot, state))
    if call.route == "compare_lots":
        lots = list(call.lot_ids)
        if len(lots) == 1:
            focus = _this_lot(state)
            if focus is not None and focus != lots[0]:
                lots = [focus, lots[0]]
        elif not lots:
            lots = list(state.focus_lot_ids if len(state.focus_lot_ids) >= 2 else state.listed_lot_ids)
        if len(lots) < 2:
            return Resolution(needs_input="too_few_lots")
        return Resolution(call=call.model_copy(update={"lot_ids": tuple(lots)}), cursor=state.cursor)
    if call.route == "study" and not call.lot_ids:
        lot = _this_lot(state)
        if lot is not None:
            return Resolution(call=call.model_copy(update={"lot_ids": (lot,)}), cursor=_cursor_for(lot, state))
    return Resolution(call=call, cursor=state.cursor)
