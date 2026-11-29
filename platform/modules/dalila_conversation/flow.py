"""dalila_conversation flow: the explicit transition table of the guided request, pure and total in its domain.

Steps: `governorate → [sector] → zone → area → ranked → done`; the sector step exists only while the catalogue
lists sectors. `fill` applies one typed sentence (governorate, zone, area) through the same transitions. `restart` clears everything but the language and the
script. Going back to a zone from `ranked` is the widening path of a thin result. At `done`, another shown lot can
still be chosen, up to `MAX_CHOSEN_LOTS`, so a visitor can compare two or three lots; a lot already chosen and a
lot the reply did not show are refused. Any other key is refused.
"""
from modules.dalila_conversation.contract import (
    MAX_CHOSEN_LOTS, MAX_REQUESTED_AREA, RESTART_KEY, ChoiceOption, DialogueState,
)


class TransitionRefused(ValueError):
    """A choice or a surface that the current step does not take."""


def _key(prefix: str, value: object) -> str:
    return f"{prefix}:{value}"


def restart(state: DialogueState) -> DialogueState:
    """A fresh state that keeps the language and the script."""
    return DialogueState(language=state.language, script=state.script)


def settle(state: DialogueState, *, sectors_offered: bool) -> DialogueState:
    """A stored state at the sector step moves on to the zone step when no sector is offered any more."""
    if state.step == "sector" and not sectors_offered:
        return state.model_copy(update={"step": "zone"})
    return state


def next_state(state: DialogueState, *, choice: ChoiceOption | None = None, area: int | None = None,
               sectors_offered: bool = False) -> DialogueState:
    """The state after this step's answer; `TransitionRefused` when the answer does not belong to the step."""
    if choice is not None and choice.key == RESTART_KEY:
        return restart(state)
    if state.step == "governorate":
        if choice is None or choice.value is None or not choice.key.startswith("governorate:"):
            raise TransitionRefused("this step takes a governorate button")
        return state.model_copy(update={"step": "sector" if sectors_offered else "zone",
                                        "governorate_id": choice.value, "sector_code": None, "zone_code": None,
                                        "requested_area": None, "shown_lot_ids": (), "shown_lot_numbers": (), "chosen_lot_ids": ()})
    if state.step == "sector":
        if choice is None or not choice.key.startswith("sector:"):
            raise TransitionRefused("this step takes a sector button")
        return state.model_copy(update={"step": "zone", "sector_code": choice.key.removeprefix("sector:"),
                                        "zone_code": None, "requested_area": None, "shown_lot_ids": (), "shown_lot_numbers": (),
                                        "chosen_lot_ids": ()})
    if state.step == "zone":
        if choice is None or not choice.key.startswith("zone:"):
            raise TransitionRefused("this step takes a zone button")
        return state.model_copy(update={"step": "area", "zone_code": choice.value, "requested_area": None,
                                        "shown_lot_ids": (), "shown_lot_numbers": (), "chosen_lot_ids": ()})
    if state.step == "area":
        if area is None or not 1 <= area <= MAX_REQUESTED_AREA:
            raise TransitionRefused("this step takes a surface between 1 and MAX_REQUESTED_AREA")
        return state.model_copy(update={"step": "ranked", "requested_area": area})
    if state.step == "ranked":
        if choice is not None and choice.key.startswith("zone:"):
            return state.model_copy(update={"step": "area", "zone_code": choice.value, "requested_area": None,
                                            "shown_lot_ids": (), "shown_lot_numbers": ()})
        if choice is None or choice.value is None or not choice.key.startswith("lot:"):
            raise TransitionRefused("this step takes a lot button or another zone")
        if choice.value not in state.shown_lot_ids:
            raise TransitionRefused("a lot choice names one of the shown lots")
        if choice.value in state.chosen_lot_ids:
            raise TransitionRefused("a lot is chosen once")
        return state.model_copy(update={"step": "done",
                                        "chosen_lot_ids": (*state.chosen_lot_ids, choice.value)})
    if state.step == "done":
        if choice is None or choice.value is None or not choice.key.startswith("lot:"):
            raise TransitionRefused("this step takes another shown lot")
        if choice.value not in state.shown_lot_ids:
            raise TransitionRefused("a lot choice names one of the shown lots")
        if choice.value in state.chosen_lot_ids:
            raise TransitionRefused("a lot is chosen once")
        if len(state.chosen_lot_ids) >= MAX_CHOSEN_LOTS:
            raise TransitionRefused("at most MAX_CHOSEN_LOTS lots are chosen")
        return state.model_copy(update={"chosen_lot_ids": (*state.chosen_lot_ids, choice.value)})
    raise TransitionRefused("the request flow is finished; restart to begin again")


def fill(state: DialogueState, *, governorate: ChoiceOption | None = None, zone: ChoiceOption | None = None,
         area: int | None = None, area_unclear: bool = False, sectors_offered: bool = False) -> DialogueState:
    """Apply the answers of one typed sentence through `next_state`, in flow order (governorate, [sector], zone, area).

    An area met before the area step is kept in `requested_area` (the pending area); an unclear area drops a stored
    one. `pending_term` is not touched: the service clears it. A sentence is read at the governorate, sector and
    zone steps. A zone named in the sentence while the sector step is open skips that step (no sector is assumed:
    `sector_code` stays `None`), since the visitor already picked the zone.
    """
    if state.step not in ("governorate", "sector", "zone") \
            or (governorate is not None and governorate.key == RESTART_KEY) \
            or (zone is not None and zone.key == RESTART_KEY):
        raise TransitionRefused("a sentence is read at the governorate, sector and zone steps only, and never restarts")
    pending = None if area_unclear else (area if area is not None else state.requested_area)
    if state.step == "governorate" and governorate is not None:
        state = next_state(state, choice=governorate, sectors_offered=sectors_offered)
    if state.step == "sector" and zone is not None:
        state = state.model_copy(update={"step": "zone", "sector_code": None})
    if state.step == "zone" and zone is not None:
        state = next_state(state, choice=zone, sectors_offered=sectors_offered)
    if pending is None:
        return state.model_copy(update={"requested_area": None})
    if state.step == "area":
        return next_state(state, area=pending, sectors_offered=sectors_offered)
    return state.model_copy(update={"requested_area": pending})
