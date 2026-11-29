"""dalila_conversation choices: every button is built by code from the lots that actually exist.

`group_lots` is the only source: a governorate or a zone with no lot gets no button. Labels are written in French,
Arabic, English, German and Turkish here; the dump has no governorate name column, so governorate names come from `dalila_tools`
(`config/governorates.yaml`, inferred from the zones of each code, `to_confirm`, #218), and a code without a name
keeps the code as its label. Lot buttons never carry a value the screen did not show.
"""
from modules.dalila_conversation.contract import (
    MAX_CHOSEN_LOTS, RESTART_KEY, SECTOR_OTHER, ChoiceOption, DialogueState,
)
from modules.dalila_tools import contract as tools

ANY_ZONE_KEY = "zone:any"


def _option(key: str, *, fr: str, ar: str, en: str, de: str, tr: str, value: int | None) -> ChoiceOption:
    return ChoiceOption(key=key, labels={"fr": fr, "ar": ar, "en": en, "de": de, "tr": tr}, value=value)


def _named(key: str, fr: str, ar: str, value: int | None) -> ChoiceOption:
    """A button named after recorded data: the name is shown as recorded in English, German and Turkish.

    Zone and governorate names exist in French and Arabic only (`to_confirm`); no name is translated or invented,
    so the Latin-script languages read the recorded French name (the callers already fall back to the Arabic one when French is missing)."""
    return _option(key, fr=fr, ar=ar, en=fr, de=fr, tr=fr, value=value)


def governorate_choices() -> list[ChoiceOption]:
    """One button per governorate that holds at least one visible lot, in code order."""
    grouping = tools.group_lots(by="governorate")
    names = tools.governorate_names()
    options = []
    for group in grouping.groups:
        if group.key is None or group.lot_count == 0:
            continue
        name = names.get(group.key)
        if name:
            options.append(_named(f"governorate:{group.key}", name.name_fr, name.name_ar, group.key))
        else:
            options.append(_option(f"governorate:{group.key}", fr=f"Gouvernorat {group.key}",
                                   ar=f"ولاية {group.key}", en=f"Governorate {group.key}",
                                   de=f"Gouvernorat {group.key}", tr=f"Vilayet {group.key}", value=group.key))
    return options


def sectors_offered() -> bool:
    """True when the incentive vocabulary lists at least one sector."""
    return bool(tools.incentive_sector_options())


def sector_choices() -> list[ChoiceOption]:
    """One button per sector of the vocabulary in file order, "other", then restart; none when the list is empty."""
    options = [_named(f"sector:{o.slug}", o.label_fr, o.label_ar, None) for o in tools.incentive_sector_options()]
    if not options:
        return []
    return [*options, _option(f"sector:{SECTOR_OTHER}", fr="Autre secteur", ar="قطاع آخر", en="Other sector",
                                         de="Anderer Sektor", tr="Diğer sektör", value=None), restart_choice()]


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
        if group.zone_name_fr or group.zone_name_ar:
            fr = group.zone_name_fr or group.zone_name_ar
            ar = group.zone_name_ar or group.zone_name_fr
            options.append(_named(f"zone:{group.key}", fr, ar, group.key))
        else:
            options.append(_option(f"zone:{group.key}", fr=f"Zone {group.key}", ar=f"منطقة {group.key}",
                                   en=f"Zone {group.key}", de=f"Zone {group.key}", tr=f"Bölge {group.key}",
                                   value=group.key))
    if options:
        options.append(_option(ANY_ZONE_KEY, fr="Toutes les zones", ar="كل المناطق", en="All zones",
                               de="Alle Zonen", tr="Tüm bölgeler", value=None))
    return options


def lot_choices(shown_lot_ids: tuple[int, ...], shown_lot_numbers: tuple[str | None, ...] = ()) -> list[ChoiceOption]:
    """One button per lot the reply showed, in rank order. The label carries AFI's lot number (the id when the lot
    has none, or for a state saved before numbers were kept); the key and the value stay the id."""
    numbers = shown_lot_numbers if len(shown_lot_numbers) == len(shown_lot_ids) else (None,) * len(shown_lot_ids)
    options = []
    for lot_id, number in zip(shown_lot_ids, numbers):
        shown = number.strip() if number and number.strip() else str(lot_id)
        options.append(_option(f"lot:{lot_id}", fr=f"Lot {shown}", ar=f"القطعة {shown}", en=f"Lot {shown}",
                               de=f"Grundstück {shown}", tr=f"Parsel {shown}", value=lot_id))
    return options


def restart_choice() -> ChoiceOption:
    return _option(RESTART_KEY, fr="Recommencer", ar="البدء من جديد", en="Restart", de="Neu beginnen",
                   tr="Yeniden başla", value=None)


def choices_for(state: DialogueState) -> list[ChoiceOption]:
    """The buttons of the current step; the surface step has no choice but the global restart."""
    if state.step == "governorate":
        return governorate_choices()
    if state.step == "sector":
        return sector_choices()
    if state.step == "zone":
        return [*zone_choices(state.governorate_id), restart_choice()]
    if state.step == "area":
        return [restart_choice()]
    if state.step == "ranked":
        # an empty ranking offers only the widening path, so every key it shows is one it accepts
        return widen_choices(state) if not state.shown_lot_ids else [
            *lot_choices(state.shown_lot_ids, state.shown_lot_numbers), restart_choice()]
    if state.step == "done":
        # another shown lot can still be chosen, up to the cap; a chosen lot is never offered twice
        numbers = state.shown_lot_numbers or (None,) * len(state.shown_lot_ids)
        pairs = [(lot_id, number) for lot_id, number in zip(state.shown_lot_ids, numbers)
                 if lot_id not in state.chosen_lot_ids]
        remaining = tuple(lot_id for lot_id, _ in pairs)
        remaining_numbers = tuple(number for _, number in pairs) if state.shown_lot_numbers else ()
        return [*lot_choices(remaining, remaining_numbers), restart_choice()] if len(state.chosen_lot_ids) < MAX_CHOSEN_LOTS \
            else [restart_choice()]
    return []


def widen_choices(state: DialogueState) -> list[ChoiceOption]:
    """The buttons of an empty result: another zone, or start again."""
    zones = [option for option in zone_choices(state.governorate_id) if option.value is not None]
    return [*zones, restart_choice()]
