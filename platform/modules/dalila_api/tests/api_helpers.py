"""Fixtures shared by the `dalila_api` tests: fake integrators, a memory limiter and an in-memory Dalila world.

The world and the scripted agent are a local copy of `dalila_conversation`'s test doubles (a module may only see
another module through its contract). The agent is replaced on `modules.agent.contract.run`, which the dialogue
service calls, and the reads plugin is `dalila_tools.contract.use_reads`.
"""
from contextlib import contextmanager
from datetime import datetime, timezone

from modules.agent.contract import AgentReply, Fact
from modules.dalila_api.service import scoped_device_id
from modules.dalila_data.contract import ImportReport, Lot, LotSearch, Zone
from modules.dalila_tools import contract as tools_service
from modules.identity.contract import ApiClient, IntegratorPolicy, NotAuthenticated

FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)
DEVICE = "device-0123456789ab"
OTHER_DEVICE = "device-ba9876543210fe"
SECRET = "s" * 43
HOST = "integrator.example"


def api_client(key_id: str = "a" * 12, *, domains=(HOST,), rate_per_minute: int = 60,
               scopes=("conversation",), allow_no_origin: bool = True, active: bool = True) -> ApiClient:
    policy = IntegratorPolicy(domains=list(domains), rate_per_minute=rate_per_minute, scopes=list(scopes),
                              allow_no_origin=allow_no_origin)
    return ApiClient(id=key_id, name=f"Client {key_id}", scopes=list(scopes), active=active, policy=policy)


def api_key(client: ApiClient) -> str:
    return f"dik_{client.id}_{SECRET}"


def install_identity(monkeypatch, *clients: ApiClient) -> dict[str, ApiClient]:
    """`authorize` resolves exactly these keys; everything else is NotAuthenticated, as identity does."""
    by_key = {api_key(client): client for client in clients}

    def authenticate(key, *, repo=None):
        client = by_key.get(key) if isinstance(key, str) else None
        if client is None or not client.active:
            raise NotAuthenticated("Clé d'intégrateur invalide.")
        return client

    monkeypatch.setattr("modules.identity.contract.authenticate_api_key", authenticate)
    return by_key


def zone(code: int, governorate_id: int, *, visible: bool = True) -> Zone:
    return Zone(code=code, name_fr=f"Zone {code}", name_ar=f"منطقة {code}", governorate_id=governorate_id,
                visible=visible, sanitized=False, location_status="missing", has_outline=False)


def lot(lot_id: int, zone_code: int, *, lot_number: str = "A", area: int | None = 5000) -> Lot:
    return Lot(lot_id=lot_id, zone_code_raw=str(zone_code), zone_code=zone_code, lot_number=lot_number,
               area_subdivided=area, footprint_status="missing")


class FakeReads:
    """A small in-memory dalila_data: the shapes `dalila_tools` reads, nothing else."""

    def __init__(self, lots: list[Lot], zones: list[Zone]) -> None:
        self.lots, self.zones = lots, zones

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
            found_zone = by_code[found.zone_code]
            if lot_filter.zone_codes is not None and found_zone.code not in lot_filter.zone_codes:
                continue
            if lot_filter.governorate_ids is not None and found_zone.governorate_id not in lot_filter.governorate_ids:
                continue
            kept.append(found)
        kept.sort(key=lambda found: (found.zone_code, found.lot_number or "", found.lot_id))
        return LotSearch(lots=kept[:limit] if limit else kept, total=len(kept), excluded={})

    def list_zone_amenities(self, zone_codes, amenity_ids=None):
        return []


def world() -> FakeReads:
    """Governorate 10 holds a zone with four lots; governorate 20 holds a zone with three."""
    zones = [zone(1, 10), zone(2, 10), zone(3, 20)]
    lots = [lot(1001, 1, lot_number="A"), lot(1002, 1, lot_number="B"), lot(1003, 1, lot_number="C"),
            lot(1004, 1, lot_number="D"), lot(3001, 3, lot_number="A"), lot(3002, 3, lot_number="B"),
            lot(3003, 3, lot_number="C")]
    return FakeReads(lots, zones)


@contextmanager
def using(fake: FakeReads):
    with tools_service.use_reads(fake):
        yield fake


def stub_agent(monkeypatch, *, text: str) -> dict:
    """A clean or adversarial sentence the gate sees, with the tool facts code produced; returns the calls."""
    calls: dict = {"count": 0, "requests": []}

    def run(spec, request) -> AgentReply:
        calls["count"] += 1
        calls["requests"].append(request)
        result = tools_service.rank_lots(**request.context)
        facts = [Fact(token=f"⟦F{index}⟧", display=str(ranked.lot.lot_id), kind="identifier", source="tool",
                      tool="rank_lots", path="ranked.lot.lot_id")
                 for index, ranked in enumerate(result.ranked, start=1)]
        facts.append(Fact(token="⟦F99⟧", display=str(result.candidates), kind="number", source="tool",
                          tool="rank_lots", path="candidates"))
        return AgentReply(text=text, outcome="answered", route="rank", facts=facts, outputs={"rank_lots": result})

    monkeypatch.setattr("modules.agent.contract.run", run)
    return calls


def scoped(client: ApiClient, device: str = DEVICE) -> str:
    return scoped_device_id(client, device)
