"""Composition of the study from the Dalila contracts: one data import, one visibility lookup, a publication filter."""
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from modules.dalila_data import contract as _data
from modules.dalila_data.contract import ImportReport, Lot, Zone
from modules.dalila_tools import contract as _tools
from modules.dalila_tools.contract import (
    CatalogueResult, DataChanged, DataNotImported, LotFacts, LotSheet, RankingResult, SubjectNotFound, ZoneSheet,
)
from modules.dalila_study.contract import (
    Study, StudyDistance, StudyIncentive, StudyIncentives, StudyLot, StudyNotFound, StudyRankRow, StudyRanking,
    StudyRequest, StudyUnavailable, StudyZone,
)
from modules.guards.contract import GuardsError, redact_personal_data

RANK_TOP = 20
ROWS_PRINTED = 5
PROXIMITY_KINDS: tuple[str, ...] = ("port", "airport", "station")
MIN_DIGIT_RUN = 6
_BIDI_CONTROLS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_RUN_SEPARATORS = frozenset(".-/()")


class _DefaultSource:
    """The reads of the composition, straight from the `dalila_data` and `dalila_tools` contracts."""

    def last_import(self) -> ImportReport | None:
        return _data.last_import()

    def list_zones(self, *, visible_only: bool) -> list[Zone]:
        return _data.list_zones(visible_only=visible_only)

    def get_lot(self, lot_id: int) -> Lot | None:
        return _data.get_lot(lot_id)

    def zone_sheet(self, zone_code: int) -> ZoneSheet:
        return _tools.zone_sheet(zone_code=zone_code)

    def lot_sheet(self, lot_id: int) -> LotSheet:
        return _tools.lot_sheet(lot_id=lot_id)

    def rank_lots(self, **filters: Any) -> RankingResult:
        return _tools.rank_lots(**filters)

    def check_incentives(self, **profile: Any) -> CatalogueResult:
        return _tools.check_incentives(**profile)

    def amenity_kinds(self) -> dict[int, str]:
        return _tools.amenity_kinds()


_source: Any = _DefaultSource()


@contextmanager
def use_source(source: Any) -> Iterator[Any]:
    global _source
    previous = _source
    _source = source
    try:
        yield source
    finally:
        _source = previous


# ---- publication filter ----------------------------------------------------------------------------------------

def _longest_digit_run(value: str) -> int:
    """Longest run of decimal digits, ignoring spaces, dots, dashes, slashes, parentheses and a leading plus."""
    best = run = 0
    for char in value:
        if char.isdecimal():
            run += 1
            best = max(best, run)
        elif char.isspace() or char in _RUN_SEPARATORS or (char == "+" and run == 0):
            continue
        else:
            run = 0
    return best


def _strip_bidi_controls(value: str) -> str:
    return _BIDI_CONTROLS.sub("", value)


def publishable(value: str) -> bool:
    """True when a copied string may be printed: the guards scan finds nothing and no run of 6 or more digits."""
    if _longest_digit_run(value) >= MIN_DIGIT_RUN:
        return False
    return not redact_personal_data(value).removed


def _publish_name(fr: str | None, ar: str | None) -> tuple[str | None, str | None, bool]:
    """The zone names after cleaning and filtering; both are dropped together when either is refused."""
    names = [None if value is None else _strip_bidi_controls(value) for value in (fr, ar)]
    if all(name is None or publishable(name) for name in names):
        return names[0], names[1], False
    return None, None, True


def _publish_number(number: str | None) -> tuple[str | None, bool]:
    if number is None:
        return None, False
    cleaned = _strip_bidi_controls(number)
    return (cleaned, False) if publishable(cleaned) else (None, True)


# ---- mapping ---------------------------------------------------------------------------------------------------

def _distance(key: str, recorded: Any, straight: Any) -> StudyDistance:
    if recorded.status == "known" and recorded.km is not None:
        return StudyDistance(key=key, known=True, km=recorded.km, basis="recorded")
    if straight.status == "known" and straight.km is not None:
        return StudyDistance(key=key, known=True, km=straight.km, basis="straight_line")
    return StudyDistance(key=key, known=False, basis="unknown")


def _services(sheet_services: list[Any]) -> list[StudyDistance]:
    # an unknown category is kept under the neutral key "other"; its slug is never copied
    return [
        _distance(line.category if line.known_category else "other", line.recorded, line.straight_line)
        for line in sheet_services]


def _proximity(zone: ZoneSheet) -> list[StudyDistance]:
    by_kind = {item.kind: item for item in zone.proximity}
    result = []
    for kind in PROXIMITY_KINDS:
        item = by_kind.get(kind)
        if item is not None and item.nearest_km is not None:
            result.append(StudyDistance(key=kind, known=True, km=item.nearest_km, basis="recorded"))
        else:
            result.append(StudyDistance(key=kind, known=False, basis="unknown"))
    return result


def _study_zone(sheet: ZoneSheet) -> StudyZone:
    name_fr, name_ar, masked = _publish_name(sheet.name_fr, sheet.name_ar)
    return StudyZone(
        code=sheet.code, name_fr=name_fr, name_ar=name_ar, name_masked=masked, area_total=sheet.area_total,
        area_to_develop=sheet.area_to_develop, created_year=sheet.created_year, sanitized=sheet.sanitized,
        sanitation_year=sheet.sanitation_year, lot_count=sheet.lot_count, direct_jobs=sheet.direct_jobs)


def _study_lot(facts: LotFacts) -> StudyLot:
    number, masked = _publish_number(facts.lot_number)
    return StudyLot(lot_id=facts.lot_id, lot_number=number, number_masked=masked, area=facts.area)


def _rank_row(item: Any) -> StudyRankRow:
    facts = item.lot
    number, number_masked = _publish_number(facts.lot_number)
    name_fr, name_ar, name_masked = _publish_name(facts.zone_name_fr, facts.zone_name_ar)
    return StudyRankRow(
        rank=item.rank, lot_id=facts.lot_id, lot_number=number, number_masked=number_masked,
        zone_code=facts.zone_code, zone_name_fr=name_fr, zone_name_ar=name_ar, zone_name_masked=name_masked,
        area=facts.area, score=item.score, max_score=item.max_score)


def _ranking(
    ranking: RankingResult, scope: str, requested_area: int | None, subject_lot_id: int | None,
) -> StudyRanking:
    ranked = sorted(ranking.ranked, key=lambda item: item.rank)
    subject_rank = None
    subject_in_top = None
    if subject_lot_id is not None:
        subject_rank = next((item.rank for item in ranked if item.lot.lot_id == subject_lot_id), None)
        subject_in_top = subject_rank is not None
    return StudyRanking(
        scope=scope, requested_area=requested_area, candidates=ranking.candidates,
        rows=[_rank_row(item) for item in ranked[:ROWS_PRINTED]], subject_rank=subject_rank,
        subject_in_top=subject_in_top, weights_to_confirm=ranking.config.status == "to_confirm")


def _incentives(result: CatalogueResult) -> StudyIncentives:
    entries = []
    for item in result.evaluations:
        title_fr, title_ar, masked = _publish_name(item.title_fr, item.title_ar)
        entries.append(StudyIncentive(
            title_fr=title_fr, title_ar=title_ar, title_masked=masked, to_confirm=item.presented_as == "to_confirm"))
    return StudyIncentives(entries=entries, empty=not result.evaluations)


# ---- composition -----------------------------------------------------------------------------------------------

def _check_one_version(imported: ImportReport, versions: list[Any]) -> None:
    present = [version for version in versions if version is not None]
    if any(version.run_id != imported.run_id for version in present):
        raise StudyUnavailable("data_changed")
    if len({version.content_digest for version in present}) > 1:
        raise StudyUnavailable("data_changed")


def _visible_subject(source: Any, request: StudyRequest) -> int:
    """The visible zone code of the subject; the same reads happen whatever the reason of a refusal."""
    visible = {zone.code for zone in source.list_zones(visible_only=True)}
    if request.zone_code is not None:
        code = request.zone_code
    else:
        lot = source.get_lot(request.lot_id)
        code = None if lot is None else lot.zone_code
    if code is None or code not in visible:
        raise StudyNotFound("not found")
    return code


def _compose(request: StudyRequest) -> Study:
    source = _source
    imported = source.last_import()
    if imported is None:
        raise StudyUnavailable("not_imported")
    zone_code = _visible_subject(source, request)
    if request.lot_id is not None:
        lot_sheet = source.lot_sheet(request.lot_id)
        zone_sheet = lot_sheet.zone
    else:
        lot_sheet = None
        zone_sheet = source.zone_sheet(request.zone_code)
    if zone_sheet.governorate_id is not None:
        scope, filters = "governorate", {"governorate_id": zone_sheet.governorate_id}
    else:
        scope, filters = "zone", {"zone_code": zone_code}
    ranking = source.rank_lots(requested_area=request.requested_area, top=RANK_TOP, **filters)
    incentives = source.check_incentives(area_needed=request.requested_area, zone_code=zone_code)
    versions = [zone_sheet.data_version, ranking.data_version, incentives.data_version]
    if lot_sheet is not None:
        versions.append(lot_sheet.data_version)
    _check_one_version(imported, versions)
    known_kinds = set(source.amenity_kinds().values())
    amenities = sorted({line.kind for line in zone_sheet.amenities if line.kind in known_kinds})
    sheet_services = lot_sheet.services if lot_sheet is not None else zone_sheet.services
    return Study(
        subject="lot" if lot_sheet is not None else "zone",
        zone=_study_zone(zone_sheet),
        lot=_study_lot(lot_sheet.lot) if lot_sheet is not None else None,
        proximity=_proximity(zone_sheet), services=_services(sheet_services), amenities=amenities,
        ranking=_ranking(ranking, scope, request.requested_area, request.lot_id),
        incentives=_incentives(incentives), synthetic_data=imported.source_sha256 is None)


def compose_study(request: StudyRequest) -> Study:
    """Build the language-neutral study of a lot or a zone from one data import."""
    try:
        return _compose(request)
    except (StudyNotFound, StudyUnavailable):
        raise
    except SubjectNotFound:
        raise StudyNotFound("not found") from None
    except DataNotImported:
        raise StudyUnavailable("not_imported") from None
    except DataChanged:
        raise StudyUnavailable("data_changed") from None
    except GuardsError:
        raise StudyUnavailable("guards_unavailable") from None
    except RuntimeError as error:
        if "is not migrated" in str(error):
            raise StudyUnavailable("not_migrated") from None
        raise
