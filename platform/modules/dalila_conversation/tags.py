"""dalila_conversation tags: every tag is emitted by code, never by the model.

`ZONE` names the chosen zone, `LOT` and `PDF` one each per ranked lot (the PDF is the lot sheet behind the tag and
is not built yet) and both show AFI's lot number as their label (the ref stays the id), `CHOIX` records a preference only: nothing is reserved, sent or notified (BF18).
"""
from modules.dalila_conversation.contract import DialogueState, RankedLotView, Tag


def for_reply(state: DialogueState, ranked: list[RankedLotView]) -> list[Tag]:
    """The tags of a reply: the zone, then per ranked lot its lot and PDF tags, then the recorded choices."""
    tags: list[Tag] = []
    if state.zone_code is not None:
        tags.append(Tag(kind="ZONE", ref=state.zone_code))
    for view in ranked:
        tags.append(Tag(kind="LOT", ref=view.lot_id, label=view.lot_number))
        tags.append(Tag(kind="PDF", ref=view.lot_id, label=view.lot_number))
    numbers = dict(zip(state.shown_lot_ids, state.shown_lot_numbers))
    for lot_id in state.chosen_lot_ids:
        tags.append(Tag(kind="CHOIX", ref=lot_id, label=numbers.get(lot_id)))
    return tags
