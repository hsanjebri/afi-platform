"""Fixtures shared by the `dalila_conversation` tests: an in-memory Dalila world and a scripted agent.

The world honours the zone rules the real search applies (visible zones only, lots of a governorate) and keeps the
import record stable so `dalila_tools` provenance accepts it. Nothing here touches PostgreSQL or Redis.
"""
from contextlib import contextmanager
from datetime import datetime, timezone

from modules.agent.contract import AgentReply
from modules.dalila_conversation import choices, service
from modules.dalila_data.contract import ImportReport, Lot, LotSearch, Zone
from modules.dalila_tools import contract as tools_service
from modules.dalila_tools.contract import SectorOption

FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)
DEVICE = "device-0123456789ab"
ANOTHER_DEVICE = "device-ba9876543210fe"


def labels(fr: str, ar: str, en: str | None = None, de: str | None = None, tr: str | None = None) -> dict[str, str]:
    """The five labels of a button; a language left out reads the French one (a recorded name is not translated)."""
    return {"fr": fr, "ar": ar, "en": en or fr, "de": de or fr, "tr": tr or fr}


def zone(code: int, governorate_id: int, *, name_fr: str | None = None, visible: bool = True) -> Zone:
    return Zone(code=code, name_fr=name_fr or f"Zone {code}", name_ar=f"منطقة {code}", governorate_id=governorate_id,
                visible=visible, sanitized=False, location_status="missing", has_outline=False)


def lot(lot_id: int, zone_code: int, *, lot_number: str = "A", area: int | None = 5000) -> Lot:
    return Lot(lot_id=lot_id, zone_code_raw=str(zone_code), zone_code=zone_code, lot_number=lot_number,
               area_subdivided=area, footprint_status="missing")


class FakeReads:
    """A small in-memory dalila_data: the shapes `dalila_tools` reads, nothing else."""

    def __init__(self, lots: list[Lot], zones: list[Zone]) -> None:
        self.lots, self.zones = lots, zones
        self.amenity_calls: list[tuple[list[int], list[int] | None]] = []

    def last_import(self) -> ImportReport:
        return ImportReport(run_id="run-1", finished_at=FINISHED, content_sha256="digest-1", rows={}, issues={})

    def list_zones(self, *, visible_only: bool = False) -> list[Zone]:
        return [found for found in self.zones if found.visible or not visible_only]

    def search_lots(self, lot_filter, *, limit: int | None = None) -> LotSearch:
        visible = {found.code for found in self.zones if found.visible}
        by_code = {found.code: found for found in self.zones}
        kept = []
        for found in self.lots:
            if found.zone_code not in visible:
                continue
            zone = by_code[found.zone_code]
            if lot_filter.zone_codes is not None and zone.code not in lot_filter.zone_codes:
                continue
            if lot_filter.governorate_ids is not None and zone.governorate_id not in lot_filter.governorate_ids:
                continue
            kept.append(found)
        kept.sort(key=lambda found: (found.zone_code, found.lot_number or "", found.lot_id))
        return LotSearch(lots=kept[:limit] if limit else kept, total=len(kept), excluded={})

    def list_zone_amenities(self, zone_codes, amenity_ids=None):
        self.amenity_calls.append((list(zone_codes), None if amenity_ids is None else list(amenity_ids)))
        return []

    # the sheet reads (#297): a recorded zone and lot, and nothing recorded about outlines, amenities, documents,
    # indicators or services, so the facts tell what is missing instead of inventing it
    def get_zone(self, code):
        return next((found for found in self.zones if found.code == code), None)

    def get_lot(self, lot_id):
        return next((found for found in self.lots if found.lot_id == lot_id), None)

    def list_lots(self, zone_code=None, *, state_codes=None):
        return sorted((found for found in self.lots if zone_code is None or found.zone_code == zone_code),
                      key=lambda found: found.lot_id)

    def zone_outline(self, code):
        return None

    def zone_amenities(self, zone_code):
        return []

    def zone_documents(self, zone_code):
        return []

    def zone_indicators(self, zone_code):
        return None

    def zone_service_distances(self, zone_codes, categories=None):
        return []

    def lot_service_distances(self, lot_ids, categories=None):
        return []


def world() -> FakeReads:
    """Two governorates: 10 holds a zone with four lots and a zone with two, 20 holds a zone with three."""
    zones = [zone(1, 10, name_fr="Zone du port"), zone(2, 10), zone(3, 20), zone(4, 20)]
    lots = [
        lot(1001, 1, lot_number="A", area=4800),
        lot(1002, 1, lot_number="B", area=5000),
        lot(1003, 1, lot_number="C", area=5200),
        lot(1004, 1, lot_number="D", area=5000),
        lot(2001, 2, lot_number="A", area=4000),
        lot(2002, 2, lot_number="B", area=6000),
        lot(3001, 3, lot_number="A", area=4500),
        lot(3002, 3, lot_number="B", area=5000),
        lot(3003, 3, lot_number="C", area=5500),
    ]
    return FakeReads(lots, zones)


def with_sectors(monkeypatch, *slugs: str) -> tuple[SectorOption, ...]:
    """Offer these invented sectors (labels `Secteur <slug>` / `قطاع <slug>`); other tests keep the empty catalogue."""
    options = tuple(SectorOption(slug=slug, label_fr=f"Secteur {slug}", label_ar=f"قطاع {slug}") for slug in slugs)
    monkeypatch.setattr(choices.tools, "incentive_sector_options", lambda: options)
    return options


@contextmanager
def using(fake: FakeReads):
    """Point `dalila_tools` at the fake world for the block."""
    with tools_service.use_reads(fake):
        yield fake


def stub_agent(monkeypatch, *, text: str = "Voici les lots les plus proches de votre demande.",
               outcome: str = "answered", language: str | None = None) -> dict:
    """Replace the agent by a reply made of a clean sentence the gate accepts; returns the recorded calls.

    `language` (when given) is asserted against the language of every agent request."""
    calls: dict = {"count": 0, "requests": []}

    def run(spec, request) -> AgentReply:
        calls["count"] += 1
        calls["requests"].append(request)
        if language is not None:
            assert request.language == language and spec.system_prompt
        from modules.dalila_tools import contract as tools
        result = tools.rank_lots(**request.context)
        from modules.agent.contract import Fact
        facts = [
            Fact(token=f"⟦F{index}⟧", display=str(ranked.lot.lot_id), kind="identifier", source="tool",
                 tool="rank_lots", path="ranked.lot.lot_id")
            for index, ranked in enumerate(result.ranked, start=1)
        ]
        facts.append(Fact(token="⟦F99⟧", display=str(result.candidates), kind="number", source="tool",
                          tool="rank_lots", path="candidates"))
        return AgentReply(text=text, outcome=outcome, route="rank", facts=facts, outputs={"rank_lots": result})

    monkeypatch.setattr(service.agent, "run", run)
    return calls


def failure_agent(monkeypatch) -> None:
    """The model is down: the skeleton answers `fallback` with code text and no tool output."""
    def run(spec, request) -> AgentReply:
        return AgentReply(text="", outcome="fallback", route=None, facts=[], outputs={})

    monkeypatch.setattr(service.agent, "run", run)


class FakeModels:
    """A scripted model port for the real graph: each item is a result to return or an exception to raise.

    A local copy: the agent's own test doubles are not importable from another module (`lint-imports`).
    """

    def __init__(self, generate=None, decide=None) -> None:
        self.generate_script, self.decide_script = list(generate or []), list(decide or [])
        self.generate_requests: list = []
        self.decide_requests: list = []

    @staticmethod
    def _next(script: list):
        item = script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def generate(self, request):
        self.generate_requests.append(request)
        return self._next(self.generate_script)

    def decide(self, request):
        self.decide_requests.append(request)
        return self._next(self.decide_script)


def use_models(monkeypatch, models: FakeModels) -> FakeModels:
    """Run the real graph on a scripted port (the same seam the agent's own tests use)."""
    monkeypatch.setattr("modules.agent.service.InferenceModels", lambda: models)
    return models


def gen(text: str):
    """A generate result of the `dalila.draft` task."""
    from modules.inference.contract import CallUsage, GenerateResult

    return GenerateResult(task="dalila.draft", text=text,
                          usage=CallUsage(provider="fake", model="fake", latency_ms=1, trace_id="t"))
