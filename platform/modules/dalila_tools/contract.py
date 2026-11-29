"""dalila_tools: Dalila's domain tools and map reads over the imported zones and lots (no table of its own).

Every tool is a read-only function with a typed input and output model; every count and fact cites the rows it came
from (`RowRef`, or a stated `AggregateRef`), codes stay uninterpreted, and no language model is called. The map reads
(#198) are served over HTTP by `adapters/http.py`; the tools themselves are not routes.
"""
import functools
import sys
from decimal import Decimal

from kernel.health import ModuleHealth
from modules.dalila_tools import catalogue, map_views, proximity, ranking, search, service, sheets
from modules.dalila_tools.governorates import GovernorateName
from modules.dalila_tools.models import (
    DISTANCE_KINDS, GROUP_BY_VALUES, MAX_LISTED_ROWS, MAX_WEIGHT_PLACES, TOOL_LEVEL, AggregateRef, AmenityLine,
    CatalogueEntry, CatalogueRef, CatalogueResult, Citation, CodeCount, CodeMeanings, Condition, ConditionCheck,
    ConditionField, ConditionOp, ConditionOutcome, ConfigError, ConfigRef, CountSource, Criterion, DataChanged,
    DataNotImported, DataVersion, DistanceFact, DistanceKind, DocumentLine, EntryEvaluation, ExcludedCount,
    FacilityDistance, FieldCitation, GroupBy, KindProximity, LotDetail, LotFacts, LotGroup, LotGroupInput,
    LotGrouping, LotOnMap, LotProximityInput, LotSearchInput, LotSearchResult, LotSheet, LotSheetInput, MapShape,
    ProjectProfileInput, ProximityResult, RankedLot, RankingInput, RankingResult, RowRef, ScorePart, ServiceLine,
    SectorOption, SourceTable, SubjectNotFound, ToolDescriptor, Weight, ZoneLots, ZoneMap, ZoneMarker, ZoneMarkers,
    ZoneProximityInput, ZoneSheet, ZoneSheetInput,
)

SCHEMA = None  # owns no tables

__all__ = [
    "SCHEMA", "TOOL_LEVEL", "MAX_LISTED_ROWS", "MAX_WEIGHT_PLACES", "DISTANCE_KINDS", "GROUP_BY_VALUES",
    "DistanceKind", "GroupBy", "SourceTable", "CodeMeanings", "Criterion", "ConditionField", "ConditionOp",
    "ConditionOutcome", "Weight",
    "DataNotImported", "DataChanged", "SubjectNotFound", "ConfigError",
    "RowRef", "AggregateRef", "CountSource", "FieldCitation", "DataVersion", "ConfigRef", "Citation",
    "CatalogueRef", "ExcludedCount",
    "LotFacts", "LotSearchResult", "LotGroup", "LotGrouping",
    "DistanceFact", "FacilityDistance", "KindProximity", "ProximityResult",
    "ScorePart", "RankedLot", "RankingResult",
    "ServiceLine", "AmenityLine", "DocumentLine", "CodeCount", "ZoneSheet", "LotSheet",
    "MapShape", "ZoneMarker", "ZoneMarkers", "ZoneMap", "LotOnMap", "ZoneLots", "LotDetail",
    "Condition", "CatalogueEntry", "ConditionCheck", "EntryEvaluation", "CatalogueResult",
    "LotSearchInput", "LotGroupInput", "ZoneProximityInput", "LotProximityInput", "RankingInput",
    "ZoneSheetInput", "LotSheetInput", "ProjectProfileInput", "ToolDescriptor",
    "search_lots", "group_lots", "zone_proximity", "lot_proximity", "rank_lots", "zone_sheet", "lot_sheet",
    "check_incentives", "qualify_project", "amenity_kinds", "service_categories", "incentive_sectors", "incentive_sector_options",
    "SectorOption", "TOOLS",
    "use_reads",
    "zone_markers", "zone_map", "zone_lots", "lot_detail",
    "GovernorateName", "governorate_names",
    "health",
]


def governorate_names() -> dict[int, GovernorateName]:
    """The governorate names (French, Arabic) by dump code, from `config/governorates.yaml` (#218), `to_confirm`:
    inferred from the zones of each code. A code without an entry has no name."""
    from modules.dalila_tools import governorates
    return dict(governorates.shipped())


def use_reads(source):
    """Tests only: point every tool at a substitute data source until the block ends (no database needed)."""
    return service.use_reads(source)


def health() -> ModuleHealth:
    """Module status: `ok` (the module holds no store)."""
    return ModuleHealth(module="dalila_tools", status="ok", db_schema=None)


def search_lots(
    *, zone_code: int | None = None, governorate_id: int | None = None, state_code: int | None = None,
    nature_code: int | None = None, step_code: int | None = None, min_area: int | None = None,
    max_area: int | None = None, limit: int | None = None,
) -> LotSearchResult:
    """Lots matching the filters, with the total, the exclusions and the rows cited."""
    return search.search_lots(LotSearchInput(
        zone_code=zone_code, governorate_id=governorate_id, state_code=state_code, nature_code=nature_code,
        step_code=step_code, min_area=min_area, max_area=max_area, limit=limit))


def group_lots(
    *, by: str, zone_code: int | None = None, governorate_id: int | None = None, state_code: int | None = None,
    nature_code: int | None = None, step_code: int | None = None, min_area: int | None = None,
    max_area: int | None = None,
) -> LotGrouping:
    """Lots matching the filters grouped by zone, governorate or a code, with counts and area sums."""
    return search.group_lots(LotGroupInput(
        by=by, zone_code=zone_code, governorate_id=governorate_id, state_code=state_code, nature_code=nature_code,
        step_code=step_code, min_area=min_area, max_area=max_area))


def zone_proximity(*, zone_code: int, kind: str | None = None) -> ProximityResult:
    """Recorded distances of a zone to its port, airport and station."""
    return proximity.zone_proximity(ZoneProximityInput(zone_code=zone_code, kind=kind))


def lot_proximity(*, lot_id: int, kind: str | None = None) -> ProximityResult:
    """Recorded distances of a lot's zone to its port, airport and station."""
    return proximity.lot_proximity(LotProximityInput(lot_id=lot_id, kind=kind))


def rank_lots(
    *, zone_code: int | None = None, governorate_id: int | None = None, state_code: int | None = None,
    nature_code: int | None = None, min_area: int | None = None, max_area: int | None = None,
    requested_area: int | None = None, top: int | None = None,
) -> RankingResult:
    """Lots ranked by a stated weighted score, each part explained and cited."""
    return ranking.rank_lots(RankingInput(
        zone_code=zone_code, governorate_id=governorate_id, state_code=state_code, nature_code=nature_code,
        min_area=min_area, max_area=max_area, requested_area=requested_area, top=top))


def zone_sheet(*, zone_code: int) -> ZoneSheet:
    """Everything recorded about a zone, each fact citing its rows."""
    return sheets.zone_sheet(ZoneSheetInput(zone_code=zone_code))


def lot_sheet(*, lot_id: int) -> LotSheet:
    """Everything recorded about a lot and its zone, each fact citing its rows."""
    return sheets.lot_sheet(LotSheetInput(lot_id=lot_id))


def check_incentives(
    *, sector: str | None = None, investment_amount: Decimal | None = None, direct_jobs: int | None = None,
    area_needed: int | None = None, zone_code: int | None = None,
) -> CatalogueResult:
    """Incentives of the written catalogue checked against a project profile."""
    return catalogue.check_incentives(ProjectProfileInput(
        sector=sector, investment_amount=investment_amount, direct_jobs=direct_jobs, area_needed=area_needed,
        zone_code=zone_code))


def qualify_project(
    *, sector: str | None = None, investment_amount: Decimal | None = None, direct_jobs: int | None = None,
    area_needed: int | None = None, zone_code: int | None = None,
) -> CatalogueResult:
    """Qualification rules of the written catalogue checked against a project profile."""
    return catalogue.qualify_project(ProjectProfileInput(
        sector=sector, investment_amount=investment_amount, direct_jobs=direct_jobs, area_needed=area_needed,
        zone_code=zone_code))


def amenity_kinds() -> dict[int, str]:
    """Amenity id to kind slug, as written in the loaded configuration (a copy)."""
    return dict(service.config()[0].amenities.kinds)


def service_categories() -> tuple[str, ...]:
    """Service category codes of the loaded configuration, in file order."""
    return tuple(service.config()[0].services.categories)


def zone_markers() -> ZoneMarkers:
    """Every visible zone as a map marker, with its recorded centre and its outline flag."""
    return map_views.zone_markers()


def zone_map(*, zone_code: int) -> ZoneMap:
    """One visible zone on the map: its outline row (if any) and its full sheet."""
    return map_views.zone_map(zone_code)


def zone_lots(*, zone_code: int) -> ZoneLots:
    """The lots of one visible zone with their footprints; unmatched footprints are listed apart."""
    return map_views.zone_lots(zone_code)


def lot_detail(*, lot_id: int) -> LotDetail:
    """One lot on the map: its sheet and the recorded distances of its zone (never measured from the lot)."""
    return map_views.lot_detail(lot_id)


def incentive_sectors() -> tuple[str, ...]:
    """Sector slugs of the catalogue, in file order (a copy). The agent maps the promoter's words to one of these
    slugs when it prepares the project profile; a sector outside this list is answered as undetermined."""
    return tuple(catalogue.current()[0].sectors)


def incentive_sector_options() -> tuple[SectorOption, ...]:
    """The sectors of the catalogue with their French and Arabic labels, in file order (a copy). Empty until the list
    is written (#287); the conversation offers a sector step only when this is not empty, and screens read their
    buttons from here: labels are never duplicated in a message file."""
    cat = catalogue.current()[0]
    return tuple(SectorOption(slug=slug, label_fr=cat.sector_labels[slug].fr, label_ar=cat.sector_labels[slug].ar)
                 for slug in cat.sectors)


def _late(original):
    """A tool function that looks the contract attribute up at call time, so the traced function runs when the
    contract is wrapped after loading. It keeps the original's signature and name."""
    name = original.__name__

    @functools.wraps(original)
    def call(*args, **kwargs):
        return getattr(sys.modules[__name__], name)(*args, **kwargs)
    return call


TOOLS: tuple[ToolDescriptor, ...] = (
    ToolDescriptor(
        name="search_lots",
        description="Search the lots of the visible industrial zones by zone, governorate, code or area range. "
                    "Returns the matching lots, the total, the number left out and why, and the rows cited.",
        input_model=LotSearchInput, output_model=LotSearchResult, func=_late(search_lots)),
    ToolDescriptor(
        name="group_lots",
        description="Group the lots matching the filters by zone, governorate, state code, nature code or step code. "
                    "Returns the lot count and the summed area per group, with the rows cited.",
        input_model=LotGroupInput, output_model=LotGrouping, func=_late(group_lots)),
    ToolDescriptor(
        name="zone_proximity",
        description="Distances recorded by the agency from a zone to its port, airport and railway station, "
                    "each with the facility name and the row it comes from. Nothing is estimated.",
        input_model=ZoneProximityInput, output_model=ProximityResult, func=_late(zone_proximity)),
    ToolDescriptor(
        name="lot_proximity",
        description="Distances recorded by the agency from the zone of a lot to its port, airport and railway "
                    "station, each with the facility name and the row it comes from. Nothing is estimated.",
        input_model=LotProximityInput, output_model=ProximityResult, func=_late(lot_proximity)),
    ToolDescriptor(
        name="rank_lots",
        description="Rank candidate lots with a fixed weighted score on area fit and recorded distances to port, "
                    "airport and station. Each score part is explained, weighted and cited.",
        input_model=RankingInput, output_model=RankingResult, func=_late(rank_lots)),
    ToolDescriptor(
        name="zone_sheet",
        description="Full sheet of one zone: stored fields, nearby services with recorded and straight line "
                    "distances, amenities, documents and lot counts, each fact citing its rows.",
        input_model=ZoneSheetInput, output_model=ZoneSheet, func=_late(zone_sheet)),
    ToolDescriptor(
        name="lot_sheet",
        description="Full sheet of one lot and its zone: stored fields, area, outline status and nearby services "
                    "measured from the lot centre, each fact citing its rows.",
        input_model=LotSheetInput, output_model=LotSheet, func=_late(lot_sheet)),
    ToolDescriptor(
        name="check_incentives",
        description="Check a project profile against the written incentive catalogue. Answers that no written "
                    "source exists while no cited entry exists. Entries marked to_confirm are not rules. "
                    "investment_amount is in Tunisian dinars (TND).",
        input_model=ProjectProfileInput, output_model=CatalogueResult, func=_late(check_incentives)),
    ToolDescriptor(
        name="qualify_project",
        description="Check a project profile against the written qualification catalogue. Answers that no written "
                    "source exists while no cited entry exists. Entries marked to_confirm are not rules. "
                    "investment_amount is in Tunisian dinars (TND).",
        input_model=ProjectProfileInput, output_model=CatalogueResult, func=_late(qualify_project)),
)
