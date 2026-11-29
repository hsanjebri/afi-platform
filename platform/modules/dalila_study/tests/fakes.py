"""Builders of valid dalila_tools / dalila_data contract models and a recording source, all invented."""
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from modules.dalila_data.contract import ImportReport, Lot, Zone
from modules.dalila_tools.contract import (
    AggregateRef, AmenityLine, CatalogueRef, CatalogueResult, ConfigRef, CountSource, DataVersion, DistanceFact,
    DocumentLine, EntryEvaluation, FacilityDistance, KindProximity, LotFacts, LotSheet, RankedLot, RankingResult,
    RowRef, ServiceLine, ZoneSheet,
)

SENTINEL = "LEAK-SENTINEL"
PRICE = 987654
RAW_CODE = 13579
RUN_ID = "run-leak-sentinel-1"
DIGEST = "digest-leak-sentinel-1"
FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def row_ref() -> RowRef:
    return RowRef(table="zones", column="code", value=f"{SENTINEL}-row")


def count_source() -> CountSource:
    return CountSource(aggregate=AggregateRef(table="lots", filter=f"{SENTINEL} filter", count=1))


def data_version(run_id: str = RUN_ID, digest: str = DIGEST) -> DataVersion:
    return DataVersion(run_id=run_id, content_digest=digest, finished_at=FINISHED)


def config_ref(status: str = "confirmed") -> ConfigRef:
    return ConfigRef(file="tools.yaml", digest=f"{SENTINEL}-config", status=status)


def import_report(run_id: str = RUN_ID, synthetic: bool = False) -> ImportReport:
    return ImportReport(
        run_id=run_id, finished_at=FINISHED, source_sha256=None if synthetic else "a" * 64,
        content_sha256=f"{SENTINEL}-content", rows={"zones": 1}, issues={})


def known(km: str, method: str = "as_recorded") -> DistanceFact:
    return DistanceFact(
        status="known", km=Decimal(km), method=method, recorded_source=f"{SENTINEL}-src", sources=[row_ref()])


def unknown() -> DistanceFact:
    return DistanceFact(status="unknown", unknown_reason=f"{SENTINEL}-reason")


def service_line(
    category: str = "bank", recorded: DistanceFact | None = None, straight: DistanceFact | None = None,
    known_category: bool = True,
) -> ServiceLine:
    return ServiceLine(
        category=category, name=f"{SENTINEL} service name", known_category=known_category,
        recorded=recorded or unknown(), straight_line=straight or unknown(), sources=[row_ref()])


def amenity_line(amenity_id: int, kind: str | None) -> AmenityLine:
    return AmenityLine(
        amenity_id=amenity_id, kind=kind, label_fr=f"{SENTINEL} label", label_ar=f"{SENTINEL} etiquette",
        distance=Decimal("1.5"), unit=f"{SENTINEL}-unit", value=f"{SENTINEL} value", sources=[row_ref()])


def kind_proximity(kind: str, nearest_km: str | None) -> KindProximity:
    facility = FacilityDistance(
        amenity_id=1, facility_name_fr=f"{SENTINEL} facility", facility_name_ar=f"{SENTINEL} facility",
        distance=known(nearest_km) if nearest_km else unknown())
    return KindProximity(
        kind=kind, facilities=[facility], nearest_km=None if nearest_km is None else Decimal(nearest_km),
        unknown_reason=None if nearest_km else f"{SENTINEL}-reason", sources=[row_ref()])


def zone_sheet(
    code: int = 7, name_fr: str | None = "Zone de Test", name_ar: str | None = "منطقة الاختبار",
    governorate_id: int | None = 11, data_version_: DataVersion | None = None, **overrides: Any,
) -> ZoneSheet:
    fields: dict[str, Any] = dict(
        code=code, name_fr=name_fr, name_ar=name_ar, governorate_id=governorate_id, area_total=120000,
        area_to_develop=45000, unit_price=PRICE, private_price=Decimal(PRICE), price_rate=Decimal("0.5"),
        created_year=1998, sanitized=True, sanitation_year=2015, zone_type=RAW_CODE, regional_development=RAW_CODE,
        location_status="ok", has_outline=True,
        services=[service_line("bank", known("2.5"))],
        amenities=[amenity_line(1, "water"), amenity_line(2, None)],
        proximity=[kind_proximity("port", "10.5"), kind_proximity("airport", None), kind_proximity("station", "3")],
        documents=[DocumentLine(doc_type="plan", original_name=f"{SENTINEL}.pdf", sources=[row_ref()])],
        lot_count=14, outline_ok_count=1, direct_jobs=250, data_version=data_version_ or data_version(),
        config=config_ref())
    fields.update(overrides)
    return ZoneSheet(**fields)


def lot_facts(
    lot_id: int = 101, zone_code: int | None = 7, lot_number: str | None = "A-12", area: int | None = 2500,
    zone_name_fr: str | None = "Zone de Test", zone_name_ar: str | None = "منطقة الاختبار",
) -> LotFacts:
    return LotFacts(
        lot_id=lot_id, zone_code=zone_code, zone_name_fr=zone_name_fr, zone_name_ar=zone_name_ar,
        lot_number=lot_number, area=area, area_column="area_subdivided", state_code=RAW_CODE,
        nature_code=RAW_CODE, step_code=RAW_CODE, valid_code=RAW_CODE, footprint_status="ok",
        sources=[row_ref()])


def lot_sheet(
    lot: LotFacts | None = None, zone: ZoneSheet | None = None, services: list[ServiceLine] | None = None,
    data_version_: DataVersion | None = None,
) -> LotSheet:
    return LotSheet(
        lot=lot or lot_facts(), zone=zone or zone_sheet(),
        services=services if services is not None else [service_line("bank", known("4.0"))],
        data_version=data_version_ or data_version(), config=config_ref())


def ranked(rank: int, lot: LotFacts | None = None, score: str = "0.5") -> RankedLot:
    return RankedLot(
        rank=rank, lot=lot or lot_facts(lot_id=1000 + rank, lot_number=f"L{rank}"), score=Decimal(score),
        max_score=Decimal("1"), parts=[])


def ranking_result(
    ranked_lots: list[RankedLot] | None = None, candidates: int = 30, status: str = "confirmed",
    data_version_: DataVersion | None = None,
) -> RankingResult:
    return RankingResult(
        ranked=ranked_lots if ranked_lots is not None else [ranked(1)], candidates=candidates,
        candidates_source=count_source(), tie_break=f"{SENTINEL} tie", data_version=data_version_ or data_version(),
        config=config_ref(status))


def evaluation(title_fr: str = "Prime d'invest", presented_as: str = "cited_rule") -> EntryEvaluation:
    return EntryEvaluation(
        entry=CatalogueRef(entry_id="prime", label="legal", status="active"), title_fr=title_fr,
        title_ar="حافز", outcome="applies", presented_as=presented_as)


def catalogue_result(
    evaluations: list[EntryEvaluation] | None = None, data_version_: DataVersion | None = None,
) -> CatalogueResult:
    evaluations = evaluations or []
    return CatalogueResult(
        kind="incentive", evaluations=evaluations, empty_reason=None if evaluations else "no_written_source",
        catalogue=config_ref("to_confirm"), data_version=data_version_ or data_version())


def zone(code: int = 7, visible: bool = True) -> Zone:
    return Zone(code=code, name_fr="Zone de Test", name_ar="منطقة الاختبار", visible=visible, sanitized=True,
                location_status="ok", has_outline=True)


def lot(lot_id: int = 101, zone_code: int | None = 7) -> Lot:
    return Lot(lot_id=lot_id, zone_code_raw=str(zone_code), zone_code=zone_code, lot_number="A-12",
               footprint_status="ok")


class FakeSource:
    """A StudySource that records every call as (method name, arguments) in `calls`."""

    def __init__(self, **overrides: Any) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.imported: ImportReport | None = import_report()
        self.zones: list[Zone] = [zone(7)]
        self.lots: dict[int, Lot] = {101: lot(101, 7)}
        self.zone_sheets: dict[int, ZoneSheet] = {7: zone_sheet()}
        self.lot_sheets: dict[int, LotSheet] = {101: lot_sheet()}
        self.ranking: RankingResult = ranking_result()
        self.incentives: CatalogueResult = catalogue_result()
        self.kinds: dict[int, str] = {1: "water", 3: "gas"}
        self.raises: dict[str, Exception] = {}
        for name, value in overrides.items():
            setattr(self, name, value)

    def _record(self, name: str, **arguments: Any) -> None:
        self.calls.append((name, arguments))
        if name in self.raises:
            raise self.raises[name]

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def arguments(self, name: str) -> dict[str, Any]:
        return next(arguments for called, arguments in self.calls if called == name)

    def last_import(self) -> ImportReport | None:
        self._record("last_import")
        return self.imported

    def list_zones(self, *, visible_only: bool) -> list[Zone]:
        self._record("list_zones", visible_only=visible_only)
        return [z for z in self.zones if z.visible or not visible_only]

    def get_lot(self, lot_id: int) -> Lot | None:
        self._record("get_lot", lot_id=lot_id)
        return self.lots.get(lot_id)

    def zone_sheet(self, zone_code: int) -> ZoneSheet:
        self._record("zone_sheet", zone_code=zone_code)
        return self.zone_sheets[zone_code]

    def lot_sheet(self, lot_id: int) -> LotSheet:
        self._record("lot_sheet", lot_id=lot_id)
        return self.lot_sheets[lot_id]

    def rank_lots(self, **filters: Any) -> RankingResult:
        self._record("rank_lots", **filters)
        return self.ranking

    def check_incentives(self, **profile: Any) -> CatalogueResult:
        self._record("check_incentives", **profile)
        return self.incentives

    def amenity_kinds(self) -> dict[int, str]:
        self._record("amenity_kinds")
        return dict(self.kinds)
