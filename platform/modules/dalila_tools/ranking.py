"""dalila_tools ranking: a deterministic rule with the configured weights, computed in Decimal, no model.

Every sub-score is a Decimal in [0, 1] rounded down to 4 places; weights have at most 4 places; a contribution is
`sub_score * weight`, exact and never rounded; `score` and `max_score` are exact sums. Every sub-score is at most 1, so
every contribution is at most its weight and `score <= max_score` holds without any rounding that could lift it.
An unknown criterion contributes 0 and is shown as unknown: nothing is imputed, weights are never renormalised.
"""
from collections.abc import Mapping
from decimal import ROUND_FLOOR, Decimal
from fractions import Fraction

from modules.dalila_data.contract import Lot, Zone
from modules.dalila_tools import provenance, search, service
from modules.dalila_tools.config import ToolsConfig
from modules.dalila_tools.proximity import kind_proximity
from modules.dalila_tools.models import (
    DISTANCE_KINDS, Criterion, KindProximity, LotFacts, RankedLot, RankingInput, RankingResult, RowRef, ScorePart,
)

TIE_BREAK = "Equal scores are ordered by zone code, then lot number (text order, missing last), then lot id."
_PLACES = Decimal("0.0001")
_ZERO = Decimal(0)
_ONE = Decimal(1)
_FILTER_FIELDS = ("zone_code", "governorate_id", "state_code", "nature_code", "min_area", "max_area")


def _floor4(ratio: Fraction) -> Decimal:
    """A ratio in [0, 1] rounded down to 4 decimal places, exactly (integer arithmetic, no context rounding)."""
    thousandths = (ratio * 10000).__floor__()
    return (Decimal(thousandths) / 10000).quantize(_PLACES, rounding=ROUND_FLOOR)


def _part(criterion: Criterion, weight: Decimal, status: str, sub_score: Decimal = _ZERO,
          raw_value: Decimal | None = None, method: str | None = None,
          sources: list[RowRef] | None = None) -> ScorePart:
    return ScorePart(
        criterion=criterion, status=status, raw_value=raw_value, distance_method=method,  # type: ignore[arg-type]
        sub_score=sub_score, weight=weight, contribution=sub_score * weight, sources=sources or [],
    )


def _area_fit(lot: LotFacts, requested_area: int | None, weight: Decimal) -> ScorePart:
    if requested_area is None or weight == 0:
        return _part("area_fit", weight, "not_requested")
    lot_ref = RowRef(table="lots", column="lot_id", value=str(lot.lot_id))
    if lot.area is None or lot.area <= 0:
        return _part("area_fit", weight, "unknown", sources=[lot_ref])
    low, high = min(requested_area, lot.area), max(requested_area, lot.area)
    return _part("area_fit", weight, "scored", _floor4(Fraction(low, high)), raw_value=Decimal(lot.area),
                 sources=[lot_ref])


def _distance(criterion: Criterion, lot: LotFacts, kind: KindProximity | None, weight: Decimal,
              max_km: Decimal) -> ScorePart:
    if weight == 0:
        return _part(criterion, weight, "not_requested")
    nearest = kind.nearest_km if kind is not None else None
    if kind is None or nearest is None:
        # nothing known: cite the amenity rows examined; a kind with no row carries its zero aggregate; no mapping cites nothing
        part = _part(criterion, weight, "unknown", sources=list(kind.sources) if kind is not None else [])
        if kind is not None and kind.absence_source is not None:
            part = part.model_copy(update={"absence_source": kind.absence_source})
        return part
    used = kind.facilities[0].distance.sources  # the nearest known facility comes first
    ratio = max(Fraction(0), 1 - Fraction(nearest) / Fraction(max_km))
    return _part(criterion, weight, "scored", _floor4(ratio), raw_value=nearest, method="as_recorded",
                 sources=list(used))


def score(lot: LotFacts, kinds: Mapping[str, KindProximity], requested_area: int | None,
          config: ToolsConfig) -> tuple[Decimal, Decimal, list[ScorePart]]:
    """(score, max_score, parts) of one lot; parts in the order area_fit, port, airport, station."""
    if requested_area is not None and requested_area <= 0:
        raise ValueError("requested_area must be positive")
    criteria = config.ranking.criteria
    parts = [_area_fit(lot, requested_area, criteria.area_fit.weight)]
    for name in DISTANCE_KINDS:
        criterion = getattr(criteria, name)
        parts.append(_distance(name, lot, kinds.get(name), criterion.weight, criterion.max_km))  # type: ignore[arg-type]
    total = sum((p.contribution for p in parts), _ZERO)
    maximum = sum((p.weight for p in parts if p.status != "not_requested"), _ZERO)
    return total, maximum, parts


def _words(query: RankingInput) -> str:
    parts = [f"{name} = {getattr(query, name)}" for name in _FILTER_FIELDS if getattr(query, name) is not None]
    return "lots matching " + (" and ".join(parts) if parts else "no filter")


def rank_lots(query: RankingInput) -> RankingResult:
    config, config_ref = service.config()
    top = config.ranking.default_top if query.top is None else query.top
    if top < 1:
        raise ValueError("top must be at least 1")
    if top > config.ranking.max_top:
        raise ValueError(f"top must not exceed {config.ranking.max_top}")
    if query.requested_area is not None and query.requested_area <= 0:
        raise ValueError("requested_area must be positive")

    def read() -> tuple[list[tuple[Lot, Zone]], int, list, dict[int, dict[str, KindProximity]]]:
        pairs, total, excluded = search.candidates(query, config, limit=None)
        zone_codes = sorted({zone.code for _, zone in pairs})
        ids = [i for i in (config.amenities.amenity_id_for(k) for k in DISTANCE_KINDS) if i is not None]
        rows = service.reads().list_zone_amenities(zone_codes, ids) if zone_codes and ids else []
        by_zone: dict[int, list] = {}
        for row in rows:
            by_zone.setdefault(row.zone_code, []).append(row)
        kinds = {code: {k: kind_proximity(by_zone.get(code, []), k, config, zone_code=code) for k in DISTANCE_KINDS} for code in zone_codes}
        return pairs, total, excluded, kinds

    (pairs, total, excluded, kinds), version = provenance.read_consistently(read)
    scored = []
    for lot, zone in pairs:
        facts = search.lot_facts(lot, zone, config)
        total_score, max_score, parts = score(facts, kinds[zone.code], query.requested_area, config)
        scored.append((facts, total_score, max_score, parts))
    scored.sort(key=lambda s: (-s[1], s[0].zone_code, s[0].lot_number is None, s[0].lot_number or "", s[0].lot_id))
    ranked = [RankedLot(rank=i, lot=facts, score=total_score, max_score=max_score, parts=parts)
              for i, (facts, total_score, max_score, parts) in enumerate(scored[:top], start=1)]
    lot_ids = [lot.lot_id for lot, _ in pairs]
    if len(lot_ids) == total:
        source = provenance.count_source("lots", "lot_id", lot_ids, _words(query))
    else:
        source = provenance.aggregate("lots", _words(query), total)
    return RankingResult(
        ranked=ranked, candidates=total, candidates_source=source, excluded=excluded, tie_break=TIE_BREAK,
        data_version=version, config=config_ref,
    )

