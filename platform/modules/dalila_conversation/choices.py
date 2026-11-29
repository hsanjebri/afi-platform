"""dalila_conversation choices: every button is built by code from the lots that actually exist.

`group_lots` is the only source: a governorate or a zone with no lot gets no button. Labels are written in French
and Arabic here; the dump has no governorate name column, so governorate names come from `dalila_tools`
(`config/governorates.yaml`, inferred from the zones of each code, `to_confirm`, #218), and a code without a name
keeps the code as its label. Lot buttons never carry a value the screen did not show.
"""
from modules.dalila_conversation.contract import MAX_CHOSEN_LOTS, RESTART_KEY, ChoiceOption, DialogueState
from modules.dalila_tools import contract as tools

ANY_ZONE_KEY = "zone:any"


def _option(key: str, fr: str, ar: str, value: int | None) -> ChoiceOption:
    return ChoiceOption(key=key, labels={"fr": fr, "ar": ar}, value=value)


def governorate_choices() -> list[ChoiceOption]:
    """One button per governorate that holds at least one visible lot, in code order."""
    grouping = tools.group_lots(by="governorate")
    names = tools.governorate_names()
    options = []
    for group in grouping.groups:
        if group.key is None or group.lot_count == 0:
            continue
        name = names.get(group.key)
        fr, ar = (name.name_fr, name.name_ar) if name else (f"Gouvernorat {group.key}", f"ولاية {group.key}")
        options.append(_option(f"governorate:{group.key}", fr, ar, group.key))
    return options


def zone_choices(governorate_id: int | None) -> list[ChoiceOption]:
    """One button per zone of the governorate that holds a lot, plus the "any zone" button."""
    if governorate_id is None:
        return []
    grouping = tools.group_lots(by="zone", governorate_id=governorate_id)
    options: list[ChoiceOption] = []
    for group in grouping.groups:
        if group.key is None or group.lot_count == 0:
            continue
        # the recorded names are shown as data, each language falling back to the other, then to a code label
        # (#219: the Arabic label is the Arabic name, so a derja speaker can say it)
        fr = group.zone_name_fr or group.zone_name_ar or f"Zone {group.key}"
        ar = group.zone_name_ar or group.zone_name_fr or f"منطقة {group.key}"
        options.append(_option(f"zone:{group.key}", fr, ar, group.key))
    if options:
        options.append(_option(ANY_ZONE_KEY, "Toutes les zones", "كل المناطق", None))
    return options


def lot_choices(shown_lot_ids: tuple[int, ...]) -> list[ChoiceOption]:
    """One button per lot the reply showed, in rank order."""
    return [_option(f"lot:{lot_id}", f"Lot {lot_id}", f"القطعة {lot_id}", lot_id) for lot_id in shown_lot_ids]


def restart_choice() -> ChoiceOption:
    return _option(RESTART_KEY, "Recommencer", "البدء من جديد", None)


def choices_for(state: DialogueState) -> list[ChoiceOption]:
    """The buttons of the current step; the surface step has no choice but the global restart."""
    if state.step == "governorate":
        return governorate_choices()
    if state.step == "zone":
        return [*zone_choices(state.governorate_id), restart_choice()]
    if state.step == "area":
        return [restart_choice()]
    if state.step == "ranked":
        # an empty ranking offers only the widening path, so every key it shows is one it accepts
        return widen_choices(state) if not state.shown_lot_ids else [*lot_choices(state.shown_lot_ids),
                                                                    restart_choice()]
    if state.step == "done":
        # another shown lot can still be chosen, up to the cap; a chosen lot is never offered twice
        remaining = tuple(lot_id for lot_id in state.shown_lot_ids if lot_id not in state.chosen_lot_ids)
        return [*lot_choices(remaining), restart_choice()] if len(state.chosen_lot_ids) < MAX_CHOSEN_LOTS \
            else [restart_choice()]
    return []


def widen_choices(state: DialogueState) -> list[ChoiceOption]:
    """The buttons of an empty result: another zone, or start again."""
    zones = [option for option in zone_choices(state.governorate_id) if option.value is not None]
    return [*zones, restart_choice()]
