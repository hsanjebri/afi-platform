"""Pure builder of the evaluation table: offers side by side in order of receipt, with anomaly flags.
Facts come from code, in Decimal. It never ranks, names or recommends anyone, and calls no model."""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from kernel.config import get_settings
from kernel.results import RuleResult
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import BidReceived, CommitteeSessionEntry, RecordedEntry, TenderLot
from modules.proc_rules import contract as rules
from modules.proc_evaluation.models import (
    EvaluationFlag, EvaluationTable, OfferRow, OfferStatistics, ScreeningParams, SessionRow,
)

_PCT = Decimal("0.1")
_HUNDRED = Decimal(100)


def _date(value: date | datetime | None) -> date | None:
    return value.date() if isinstance(value, datetime) else value


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _normalize(bidder: str) -> str:
    return " ".join(bidder.casefold().split())


def _pct(value: Decimal) -> Decimal:
    return value.quantize(_PCT, rounding=ROUND_HALF_UP)


def _screen_flag(code: str, screening: ScreeningParams) -> EvaluationFlag:
    cited = screening.status == "active" and screening.article is not None and screening.version is not None
    return EvaluationFlag(code=code, kind=screening.kind, rule_id=screening.rule_id, status=screening.status,
                          article=screening.article if cited else None,
                          version=screening.version if cited else None, flags=list(screening.flags))


def _data_flag(code: str) -> EvaluationFlag:
    return EvaluationFlag(code=code, kind="recommendation")


def build_table(lot: TenderLot, entries: list[RecordedEntry], screening: ScreeningParams,
                target: RuleResult | None, as_of: date) -> EvaluationTable:
    current = [e for e in entries if e.superseded_by is None
               and e.entry.kind in ("bid", "committee_session")]
    bids = sorted((e for e in current if isinstance(e.entry, BidReceived)),
                  key=lambda e: (e.entry.on, e.id if e.id is not None else 0))
    sessions = sorted((e for e in current if isinstance(e.entry, CommitteeSessionEntry)),
                      key=lambda e: (e.entry.on, e.id if e.id is not None else 0))
    opening = _date(lot.opening)
    count = len(bids)
    screen_runs = count >= screening.min_offers

    rows: list[OfferRow] = []
    for i, rec in enumerate(bids):
        bid = rec.entry
        assert isinstance(bid, BidReceived)
        others = [b.entry for j, b in enumerate(bids) if j != i]
        median_others = _median([o.amount_excl_vat for o in others]) if others else None
        deviation = (None if median_others is None
                     else _pct((bid.amount_excl_vat - median_others) / median_others * _HUNDRED))
        flags: list[EvaluationFlag] = []
        if screen_runs and median_others is not None:
            if bid.amount_excl_vat < screening.low_ratio * median_others:
                flags.append(_screen_flag("abnormally_low_screen", screening))
            if bid.amount_excl_vat > screening.high_ratio * median_others:
                flags.append(_screen_flag("far_above_screen", screening))
        name = _normalize(bid.bidder)
        if any(_normalize(o.bidder) == name for o in others):
            flags.append(_data_flag("duplicate_bidder"))
        if any(_normalize(o.bidder) != name and o.amount_excl_vat == bid.amount_excl_vat for o in others):
            flags.append(_data_flag("identical_amount"))
        if opening is not None and bid.on > opening:
            flags.append(_data_flag("bid_after_opening"))
        rows.append(OfferRow(position=i + 1, entry_id=rec.id, bidder=bid.bidder, received_on=bid.on,
                             amount_excl_vat=bid.amount_excl_vat, deviation_from_others_pct=deviation,
                             label=bid.label, flags=flags))

    statistics = None
    if bids:
        amounts = [b.entry.amount_excl_vat for b in bids]
        median = _median(amounts)
        statistics = OfferStatistics(count=count, minimum=min(amounts), maximum=max(amounts), median=median,
                                     spread_pct=_pct((max(amounts) - min(amounts)) / median * _HUNDRED))

    table_flags: list[EvaluationFlag] = []
    if count == 0:
        table_flags.append(_data_flag("no_offers"))
    elif count == 1:
        table_flags.append(_data_flag("single_offer"))
    elif not screen_runs:
        table_flags.append(EvaluationFlag(code="screening_not_run", kind=screening.kind,
                                          rule_id=screening.rule_id, status=screening.status,
                                          flags=list(screening.flags)))
    if target is not None and target.details.get("over_target"):
        table_flags.append(EvaluationFlag(code="evaluation_over_target", kind=target.kind,
                                          rule_id=target.rule_id, status=target.status,
                                          flags=list(target.flags)))
    simulated = any(e.entry.label == "simulé" for e in bids + sessions)
    if simulated:
        table_flags.append(_data_flag("simulated_entries"))

    j120 = _date(lot.j120)
    return EvaluationTable(
        lot_id=lot.id, n=lot.n, lot_label=lot.lot, as_of=as_of, opening=opening, j120=j120,
        days_to_j120=None if j120 is None else (j120 - as_of).days,
        evaluation_days=lot.evaluation_days, offers=rows,
        sessions=[SessionRow(entry_id=s.id, body=s.entry.body, number=s.entry.number, held_on=s.entry.on,
                             opinion=s.entry.opinion, label=s.entry.label) for s in sessions],
        statistics=statistics, flags=table_flags, simulated=simulated,
        label="simulé" if simulated else "recorded")


class LotUnknown(LookupError):
    """No lot has this id."""


def evaluation_table(lot_id: str, as_of: date | None = None) -> EvaluationTable:
    """Read the lot, its current entries and the catalogue's screening, then build the table. Reads only."""
    as_of = as_of or get_settings().today()
    lot = next((t for t in contracts.list_tenders() if t.id == lot_id), None)
    if lot is None:
        raise LotUnknown(lot_id)
    entries = contracts.list_entries(lot_id)
    found = rules.evaluation_screening()   # ValueError when the section is missing or invalid: no invented defaults
    screening = ScreeningParams(rule_id=found.rule_id, low_ratio=found.low_ratio, high_ratio=found.high_ratio,
                                min_offers=found.min_offers, kind=found.kind, status=found.status,
                                article=found.article, version=found.version, flags=list(found.flags))
    target = (rules.evaluation_target(lot.sent_for_evaluation, as_of, lot.evaluation_report)
              if lot.sent_for_evaluation else None)
    return build_table(lot, entries, screening, target, as_of)
