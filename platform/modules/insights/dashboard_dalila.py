"""The Dalila dashboard: four views built from released nightly summary cells and the lot supply.

Every number comes from code. Cells arrive through `service.breakdowns`, which already holds back any group with
fewer than MIN_SESSIONS sessions; this module never reads the raw summary and never turns an absent cell into 0.
Sector cells come only from `service.sector_breakdowns` (`projection.release_sector`): a day's whole partition,
and only on a day where nothing is withheld in any other Dalila view (R5).
A cell is judged on its own day: `n_sessions` is never added across days (a visitor seen on two days would count
twice), only `n_events` is summed, and only over released cells.
"""
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from modules.dalila_conversation.contract import UNANSWERED_OUTCOMES, sector_step_active
from modules.dalila_tools import contract as tools
from modules.insights.contract import (
    BreakdownRow, DalilaCell, DalilaDashboard, DemandSupply, DemandSupplyRow, GovernorateTrends, SectorLabel,
    SectorTrends, Unanswered, UnansweredDay, UnmetDemand,
)

SEARCH_COMPLETED = "dalila_conversation.search_completed"
SEARCH_UNMET = "dalila_conversation.search_unmet"
TURN_COMPLETED = "dalila_conversation.turn_completed"
EVENTS: tuple[str, ...] = (SEARCH_COMPLETED, SEARCH_UNMET, TURN_COMPLETED)


@dataclass(frozen=True)
class ZoneSupply:
    zone_code: int
    name_fr: str | None
    name_ar: str | None
    lots: int
    area: int
    area_missing: int


def load_supply() -> list[ZoneSupply]:
    """Lots per visible zone from `dalila_tools`; every lot counts, the state code is not interpreted (no meaning is
    documented), so the screen states the basis. Zone names come from the map markers (French and Arabic); a visible
    zone with no lot is listed with zero lots."""
    grouped = {g.key: g for g in tools.group_lots(by="zone").groups if g.key is not None}
    supply: list[ZoneSupply] = []
    for marker in tools.zone_markers().zones:
        group = grouped.pop(marker.code, None)
        supply.append(ZoneSupply(
            zone_code=marker.code, name_fr=marker.name_fr or (group.zone_name_fr if group else None),
            name_ar=marker.name_ar, lots=group.lot_count if group else 0, area=group.area_sum if group else 0,
            area_missing=group.area_missing if group else 0))
    for code, group in grouped.items():          # grouped lots whose zone has no marker: still supply
        supply.append(ZoneSupply(zone_code=code, name_fr=group.zone_name_fr, name_ar=None, lots=group.lot_count,
                                 area=group.area_sum, area_missing=group.area_missing))
    return sorted(supply, key=lambda z: z.zone_code)


def _cells(rows: Iterable[BreakdownRow], dimension: str, values: Iterable[str] | None = None) -> list[DalilaCell]:
    keep = None if values is None else set(values)
    return [
        DalilaCell(day=r.day, value=r.value, n_events=r.n_events, n_sessions=r.n_sessions)
        for r in sorted(rows, key=lambda r: (r.day, r.value))
        if r.dimension == dimension and r.n_events >= 1 and (keep is None or r.value in keep)
    ]


def _int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def build_demand_supply(searches: Sequence[BreakdownRow], supply: Sequence[ZoneSupply]) -> DemandSupply:
    """Searches per zone against the lots of the zone. A zone with no released demand has `None`, never 0."""
    demand: dict[int, int] = defaultdict(int)
    days: dict[int, set[date]] = defaultdict(set)
    for cell in _cells(searches, "zone_code"):
        zone = _int(cell.value)
        if zone is None:
            continue
        demand[zone] += cell.n_events
        days[zone].add(cell.day)
    rows: dict[int, DemandSupplyRow] = {}
    for zone in supply:
        rows[zone.zone_code] = DemandSupplyRow(
            zone_code=zone.zone_code, zone_name_fr=zone.name_fr, zone_name_ar=zone.name_ar,
            supply_lots=zone.lots, supply_area_m2=zone.area, supply_area_missing=zone.area_missing,
            demand_searches=demand.get(zone.zone_code), released_days=len(days.get(zone.zone_code, ())))
    for code in sorted(set(demand) - set(rows)):    # demand for a zone with no lot: the widest gap there is
        rows[code] = DemandSupplyRow(
            zone_code=code, zone_name_fr=None, zone_name_ar=None, supply_lots=0, supply_area_m2=0,
            supply_area_missing=0, demand_searches=demand[code], released_days=len(days[code]))
    return DemandSupply(rows=[rows[code] for code in sorted(rows)])


def build_unmet(unmet: Sequence[BreakdownRow]) -> UnmetDemand:
    return UnmetDemand(
        daily_total=_cells(unmet, "all"), by_zone=_cells(unmet, "zone_code"),
        by_governorate=_cells(unmet, "governorate_id"), by_area_band=_cells(unmet, "area_band"),
        by_outcome=_cells(unmet, "outcome"))


def build_governorate_trends(searches: Sequence[BreakdownRow]) -> GovernorateTrends:
    return GovernorateTrends(cells=_cells(searches, "governorate_id"))


def build_sector_trends(sectors: Sequence[BreakdownRow]) -> SectorTrends:
    """Released sector cells as they are (a code no longer in the vocabulary is still shown); no total, no `all`."""
    return SectorTrends(
        sector_captured=sector_step_active(),
        labels=[SectorLabel(code=o.slug, label_fr=o.label_fr, label_ar=o.label_ar)
                for o in tools.incentive_sector_options()],
        cells=_cells(sectors, "sector"))


def build_unanswered(turns: Sequence[BreakdownRow]) -> Unanswered:
    """Turns the guide could not answer (restate, fallback); `question` and `forgotten` are not failures."""
    by_outcome = _cells(turns, "outcome", UNANSWERED_OUTCOMES)
    unanswered: dict[date, int] = defaultdict(int)
    for cell in by_outcome:
        unanswered[cell.day] += cell.n_events
    totals = {cell.day: cell.n_events for cell in _cells(turns, "all")}
    days = []
    for day in sorted(set(unanswered) | set(totals)):
        count, total = unanswered.get(day), totals.get(day)
        rate = count / total if count is not None and total is not None else None
        days.append(UnansweredDay(day=day, unanswered=count, turns=total, rate=rate))
    return Unanswered(by_outcome=by_outcome, days=days)


def build(day_from: date, day_to: date, rows: Mapping[str, Sequence[BreakdownRow]],
          supply: Sequence[ZoneSupply], sectors: Sequence[BreakdownRow] = ()) -> DalilaDashboard:
    """The whole payload from released rows per event name, the released sector rows and the supply."""
    searches = [r for r in rows.get(SEARCH_COMPLETED, ()) if r.event_name == SEARCH_COMPLETED]
    unmet = [r for r in rows.get(SEARCH_UNMET, ()) if r.event_name == SEARCH_UNMET]
    turns = [r for r in rows.get(TURN_COMPLETED, ()) if r.event_name == TURN_COMPLETED]
    return DalilaDashboard(
        day_from=day_from, day_to=day_to,
        demand_supply=build_demand_supply(searches, supply),
        unmet_demand=build_unmet(unmet), sector_trends=build_sector_trends(
            [r for r in sectors if r.event_name == SEARCH_COMPLETED]),
        governorate_trends=build_governorate_trends(searches),
        unanswered=build_unanswered(turns))
