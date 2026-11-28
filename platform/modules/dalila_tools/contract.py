"""dalila_tools: Dalila's domain tools over the imported zones and lots (no table of its own, no HTTP route).

Every tool is a read-only function with a typed input and output model; every count and fact cites the rows it came
from (`RowRef`, or a stated `AggregateRef`), codes stay uninterpreted, and no language model is called.
"""
from kernel.health import ModuleHealth
from modules.dalila_tools.models import (
    DISTANCE_KINDS, GROUP_BY_VALUES, MAX_LISTED_ROWS, MAX_WEIGHT_PLACES, TOOL_LEVEL, AggregateRef, AmenityLine,
    CatalogueEntry, CatalogueRef, CatalogueResult, Citation, CodeCount, CodeMeanings, Condition, ConditionCheck,
    ConditionField, ConditionOp, ConditionOutcome, ConfigError, ConfigRef, CountSource, Criterion, DataChanged,
    DataNotImported, DataVersion, DistanceFact, DistanceKind, DocumentLine, EntryEvaluation, ExcludedCount,
    FacilityDistance, FieldCitation, GroupBy, KindProximity, LotFacts, LotGroup, LotGroupInput, LotGrouping,
    LotProximityInput, LotSearchInput, LotSearchResult, LotSheet, LotSheetInput, ProjectProfileInput,
    ProximityResult, RankedLot, RankingInput, RankingResult, RowRef, ScorePart, ServiceLine, SourceTable,
    SubjectNotFound, ToolDescriptor, Weight, ZoneProximityInput, ZoneSheet, ZoneSheetInput,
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
    "Condition", "CatalogueEntry", "ConditionCheck", "EntryEvaluation", "CatalogueResult",
    "LotSearchInput", "LotGroupInput", "ZoneProximityInput", "LotProximityInput", "RankingInput",
    "ZoneSheetInput", "LotSheetInput", "ProjectProfileInput", "ToolDescriptor",
    "health",
]


def health() -> ModuleHealth:
    """Module status: `ok` (the module holds no store)."""
    return ModuleHealth(module="dalila_tools", status="ok", db_schema=None)
