"""dalila_conversation tags: every tag is emitted by code, never by the model.

`ZONE` names the chosen zone, `LOT` and `PDF` one each per ranked lot (the PDF is the lot sheet behind the tag and
is not built yet), `CHOIX` records a preference only: nothing is reserved, sent or notified (BF18).
"""
from modules.dalila_conversation.contract import DialogueState, RankedLotView, Tag


def for_reply(state: DialogueState, ranked: list[RankedLotView]) -> list[Tag]:
    """The tags of a reply: the zone, then per ranked lot its lot and PDF tags, then the recorded choices."""
    tags: list[Tag] = []
    if state.zone_code is not None:
        tags.append(Tag(kind="ZONE", ref=state.zone_code))
    for view in ranked:
        tags.append(Tag(kind="LOT", ref=view.lot_id))
        tags.append(Tag(kind="PDF", ref=view.lot_id))
    for lot_id in state.chosen_lot_ids:
        tags.append(Tag(kind="CHOIX", ref=lot_id))
    return tags


def for_answer(state: DialogueState, lot_ids: tuple[int, ...] = (), study_lot_id: int | None = None) -> list[Tag]:
    """The tags of a free-text answer: the zone, a `LOT` tag per lot the answer talks about, a `PDF` tag only for the
    lot whose study is offered, then the recorded choices. Codes only, never written by a model."""
    tags: list[Tag] = []
    if state.zone_code is not None:
        tags.append(Tag(kind="ZONE", ref=state.zone_code))
    for lot_id in lot_ids:
        tags.append(Tag(kind="LOT", ref=lot_id))
    if study_lot_id is not None:
        tags.append(Tag(kind="PDF", ref=study_lot_id))
    for lot_id in state.chosen_lot_ids:
        tags.append(Tag(kind="CHOIX", ref=lot_id))
    return tags
