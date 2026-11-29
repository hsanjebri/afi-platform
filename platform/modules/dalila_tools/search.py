"""dalila_tools lot search and grouping: code only, visible and known zones only, every count cited."""
from modules.dalila_data.contract import Lot, LotFilter, Zone
from modules.dalila_tools import provenance, service
from modules.dalila_tools.config import ToolsConfig
from modules.dalila_tools.models import (
    GROUP_BY_VALUES, CountSource, ExcludedCount, LotFacts, LotGroup, LotGrouping, LotGroupInput, LotSearchInput,
    LotSearchResult, RankingInput,
)

Query = LotSearchInput | LotGroupInput | RankingInput

_FILTER_FIELDS = ("zone_code", "governorate_id", "state_code", "nature_code", "step_code", "min_area", "max_area")


def lot_facts(lot: Lot, zone: Zone, config: ToolsConfig) -> LotFacts:
    """One lot as the tools return it; its sources are the lot row, its zone row and its outline row when any."""
    column = config.lots.area_column
    sources = [provenance.row_ref("lots", "lot_id", lot.lot_id), provenance.row_ref("zones", "code", zone.code)]
    if lot.footprint_status != "missing":
        sources.append(provenance.row_ref("lot_footprints", "lot_id", lot.lot_id))
    return LotFacts(
        lot_id=lot.lot_id, zone_code=zone.code, zone_name_fr=zone.name_fr, zone_name_ar=zone.name_ar,
        lot_number=lot.lot_number, area=getattr(lot, column), area_column=column,
        area_subdivided=lot.area_subdivided, area_staked=lot.area_staked, area_sold=lot.area_sold,
        state_code=lot.state_code, nature_code=lot.nature_code, step_code=lot.step_code, valid_code=lot.valid_code,
        footprint_status=lot.footprint_status, centroid=lot.centroid, sources=sources,
    )


def _filter_words(query: Query) -> str:
    parts = [f"{name} = {getattr(query, name)}" for name in _FILTER_FIELDS if getattr(query, name, None) is not None]
    return " and ".join(parts) if parts else "no filter"


def _validate(query: Query, config: ToolsConfig, limit: int | None) -> None:
    """Refuse a bad request before anything is read."""
    for name in ("min_area", "max_area"):
        value = getattr(query, name, None)
        if value is not None and value < 0:
            raise ValueError(f"{name} must not be negative")
    if query.min_area is not None and query.max_area is not None and query.min_area > query.max_area:
        raise ValueError("min_area must not be greater than max_area")
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    if limit is not None and limit > config.search.max_limit:
        raise ValueError(f"limit must not exceed {config.search.max_limit}")


def _lot_filter(query: Query, config: ToolsConfig) -> LotFilter:
    def one(value: int | None) -> list[int] | None:
        return None if value is None else [value]

    return LotFilter(
        zone_codes=one(query.zone_code), governorate_ids=one(query.governorate_id),
        state_codes=one(query.state_code), nature_codes=one(query.nature_code),
        step_codes=one(getattr(query, "step_code", None)), area_column=config.lots.area_column,
        min_area=query.min_area, max_area=query.max_area, visible_zones_only=True,
    )


def candidates(
    query: Query, config: ToolsConfig, *, limit: int | None,
) -> tuple[list[tuple[Lot, Zone]], int, list[ExcludedCount]]:
    """Lots matching the query with their zones, the number of matches before the limit, and the exclusions by reason."""
    _validate(query, config, limit)
    reads = service.reads()
    found = reads.search_lots(_lot_filter(query, config), limit=limit)
    zones = {zone.code: zone for zone in reads.list_zones(visible_only=True)}
    pairs: list[tuple[Lot, Zone]] = []
    for lot in found.lots:
        zone = zones.get(lot.zone_code)
        if zone is None:
            raise LookupError("a lot returned for a zone that is not visible; the data changed while reading")
        pairs.append((lot, zone))
    words = _filter_words(query)
    excluded = [
        ExcludedCount(
            reason=reason, count=count,
            source=provenance.aggregate("lots", f"lots left out as {reason}, matching {words}", count),
        )
        for reason, count in sorted(found.excluded.items())
    ]
    return pairs, found.total, excluded


def _count_source(lot_ids: list[int], total: int, words: str) -> CountSource:
    if len(lot_ids) == total:
        return provenance.count_source("lots", "lot_id", lot_ids, words)
    return provenance.aggregate("lots", words, total)  # the data module did not return every matching lot


def search_lots(query: LotSearchInput) -> LotSearchResult:
    config, config_ref = service.config()
    limit = config.search.default_limit if query.limit is None else query.limit
    _validate(query, config, limit)

    def read():
        return candidates(query, config, limit=limit)

    (pairs, total, excluded), version = provenance.read_consistently(read)
    lots = [lot_facts(lot, zone, config) for lot, zone in pairs]
    words = f"lots matching {_filter_words(query)}"
    return LotSearchResult(
        lots=lots, total=total, total_source=_count_source([lot.lot_id for lot in lots], total, words),
        returned=len(lots), excluded=excluded, data_version=version, config=config_ref,
    )


def _key_of(by: str, lot: Lot, zone: Zone) -> int | None:
    if by == "zone":
        return zone.code
    if by == "governorate":
        return zone.governorate_id
    return getattr(lot, by)


def group_lots(query: LotGroupInput) -> LotGrouping:
    config, config_ref = service.config()
    if query.by not in GROUP_BY_VALUES:
        raise ValueError(f"by must be one of {GROUP_BY_VALUES}")
    _validate(query, config, None)

    def read():
        return candidates(query, config, limit=None)

    (pairs, total, excluded), version = provenance.read_consistently(read)
    buckets: dict[int | None, list[tuple[Lot, Zone]]] = {}
    for lot, zone in pairs:
        buckets.setdefault(_key_of(query.by, lot, zone), []).append((lot, zone))
    keys: list[int | None] = sorted((key for key in buckets if key is not None))
    if None in buckets:
        keys.append(None)
    words = _filter_words(query)
    column = config.lots.area_column
    groups = []
    for key in keys:
        members = buckets[key]
        areas = [getattr(lot, column) for lot, _ in members]
        lot_ids = [lot.lot_id for lot, _ in members]
        groups.append(LotGroup(
            key=key, zone_name_fr=members[0][1].name_fr if query.by == "zone" else None,
            zone_name_ar=members[0][1].name_ar if query.by == "zone" else None, lot_count=len(members),
            area_sum=sum(area for area in areas if area is not None),
            area_missing=sum(1 for area in areas if area is None), lot_ids=lot_ids,
            source=provenance.count_source("lots", "lot_id", lot_ids, f"lots with {query.by} = {key} matching {words}"),
            zone_source=provenance.row_ref("zones", "code", key) if query.by == "zone" and key is not None else None,
        ))
    return LotGrouping(
        by=query.by, groups=groups, total_lots=total, excluded=excluded, data_version=version, config=config_ref,
    )
