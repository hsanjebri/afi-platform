"""Target of a question: tender and lot references from the question and the screen, resolved through proc_contracts."""
from typing import Callable, Literal

from pydantic import BaseModel

from modules.proc_legal_assistant.parsing import TargetRef
from modules.proc_contracts.contract import TenderLot

_CLOSED = ("signed", "unsuccessful")


class Target(BaseModel):
    tender: int
    lot: TenderLot
    lots: list[TenderLot]


class TargetProblem(BaseModel):
    reason: Literal["target_unknown", "target_ambiguous", "target_incomplete"]
    ref: str | None = None


def _label(tender: int | None, lot: int | None) -> str:
    """Language-neutral reference shown in the question back to the user: `12`, `12.2` or `lot 2`."""
    if tender is None:
        return f"lot {lot}"
    return str(tender) if lot is None else f"{tender}.{lot}"


def _pick(lots: list[TenderLot]) -> TenderLot:
    """The open lot with the fewest days left to J120; ties go to the lowest lot index."""
    open_lots = [lot for lot in lots if lot.status not in _CLOSED] or lots
    return min(open_lots, key=lambda lot: (lot.days_left_to_j120 is None, lot.days_left_to_j120 or 0,
                                           lot.lot_index or 0))


def resolve_target(refs: list[TargetRef], screen: TargetRef | None,
                   get_tender: Callable[[int], list[TenderLot]]) -> Target | TargetProblem | None:
    """None without any reference; otherwise the target, or the problem to say (never a guess)."""
    every = [*refs, *([screen] if screen else [])]
    every = [r for r in every if r.tender is not None or r.lot is not None]
    if not every:
        return None
    tenders = {r.tender for r in every if r.tender is not None}
    lots = {r.lot for r in every if r.lot is not None}
    if len(tenders) > 1 or len(lots) > 1:
        return TargetProblem(reason="target_ambiguous")
    if not tenders:
        return TargetProblem(reason="target_incomplete", ref=_label(None, next(iter(lots))))
    number = next(iter(tenders))
    found = get_tender(number)
    if not found:
        return TargetProblem(reason="target_unknown", ref=_label(number, None))
    if lots:
        wanted = next(iter(lots))
        chosen = [lot for lot in found if lot.lot_index == wanted]
        if not chosen:
            return TargetProblem(reason="target_unknown", ref=_label(number, wanted))
        return Target(tender=number, lot=chosen[0], lots=found)
    return Target(tender=number, lot=_pick(found), lots=found)
