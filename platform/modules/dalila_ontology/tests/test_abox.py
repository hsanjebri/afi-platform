from datetime import UTC, datetime

import pytest
from rdflib import Graph

from modules.dalila_data import contract as data
from modules.dalila_ontology import abox
from modules.dalila_ontology.abox import AmenityFacts, DalilaReader, ImportFacts, ZoneFacts, read_facts
from modules.dalila_ontology.contract import ImportChanged
from modules.dalila_ontology.graph import build_graph
from modules.dalila_ontology.vocabulary import load_vocabulary

SENTINEL = "SENTINEL-FIELD-QQQ"


class FakeReader:
    def __init__(self, runs, zones=()):
        self.runs = list(runs)
        self.calls = 0
        self._zones = list(zones)

    def import_run(self):
        return self.runs.pop(0)

    def zones(self):
        self.calls += 1
        return list(self._zones)


def _zone(code, visible=True):
    return data.Zone(code=code, name_fr=f"zone fake {code}", name_ar=None, visible=visible, sanitized=False,
                     location_status="missing", has_outline=False, unit_price=7770013, area_total=8880017,
                     private_price=9990019)


def _patch_data(monkeypatch, zones, calls=None):
    def list_zones(*, visible_only=False):
        if calls is not None:
            calls.append(visible_only)
        return [z for z in zones if z.visible or not visible_only]

    monkeypatch.setattr(data, "list_zones", list_zones)
    monkeypatch.setattr(data, "last_import", lambda: data.ImportReport(
        run_id="run-1", finished_at=datetime(2026, 1, 1, tzinfo=UTC), content_sha256="x", rows={}, issues={}))
    monkeypatch.setattr(data, "zone_amenities", lambda code: [data.ZoneAmenity(
        id=1, zone_code=code, amenity_id=1, label_fr="Fake FR", label_ar="Fake AR", distance=12345671, unit=SENTINEL,
        value=SENTINEL)])
    monkeypatch.setattr(data, "zone_services", lambda code: [data.ZoneService(
        id=1, zone_code=code, category="hospital", name=SENTINEL, location_status="missing", distance_km=42424243,
        source=SENTINEL, manual=False)])


def test_hidden_zone_absent(monkeypatch):
    calls = []
    _patch_data(monkeypatch, [_zone(1), _zone(2, visible=False)], calls)
    facts = read_facts()
    assert calls == [True]
    assert [z.code for z in facts.zones] == [1]
    assert facts.source_import_run == "run-1"


def test_only_allowed_fields_reach_the_graph(monkeypatch):
    _patch_data(monkeypatch, [_zone(1)])
    facts = read_facts()
    built = build_graph(load_vocabulary(), facts, {1: "airport"}, ("hospital",))
    nt = built.graph.serialize(format="nt")
    for forbidden in (SENTINEL, "7770013", "8880017", "9990019", "12345671", "42424243"):
        assert forbidden not in nt
    assert "hasServiceInfo" in nt and "hasInfrastructureInfo" in nt
    assert set(ZoneFacts.model_fields) == {"code", "name_fr", "name_ar", "amenities", "service_categories"}
    assert set(AmenityFacts.model_fields) == {"amenity_id", "label_fr", "label_ar"}


def test_import_committed_during_read_retries_then_refuses():
    retry = FakeReader(["a", "b", "b", "b"])
    assert read_facts(retry).source_import_run == "b"
    assert retry.calls == 2
    always = FakeReader(["a", "b", "c", "d"])
    with pytest.raises(ImportChanged) as err:
        read_facts(always)
    assert err.value.reason == "import_changed"
    assert always.calls == 2


def test_stable_import_read_once():
    reader = FakeReader(["a", "a"], [ZoneFacts(code=1, name_fr=None, name_ar=None, amenities=(),
                                               service_categories=())])
    facts = read_facts(reader)
    assert reader.calls == 1
    assert facts.source_import_run == "a" and len(facts.zones) == 1


def test_no_import_yet_reads_nothing(monkeypatch):
    monkeypatch.setattr(data, "last_import", lambda: None)
    monkeypatch.setattr(data, "list_zones", lambda *, visible_only=False: [])
    assert read_facts(DalilaReader()) == ImportFacts(zones=(), source_import_run=None)


def test_unmapped_amenity_and_category_counted():
    zone = ZoneFacts(code=1, name_fr="Zone fake", name_ar=None, service_categories=("hospital", "nope", "nope2"),
                     amenities=(AmenityFacts(amenity_id=1, label_fr=None, label_ar=None),
                                AmenityFacts(amenity_id=99, label_fr=None, label_ar=None),
                                AmenityFacts(amenity_id=98, label_fr=None, label_ar=None)))
    built = build_graph(load_vocabulary(), ImportFacts(zones=(zone,), source_import_run=None), {1: "airport"},
                        ("hospital",))
    assert built.counts.amenity_ids_unmapped == 2
    assert built.counts.service_categories_unmapped == 2
    assert isinstance(built.graph, Graph)
    assert abox.SYNTHETIC_ABOX.exists()
