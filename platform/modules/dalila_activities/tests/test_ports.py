from modules.dalila_activities import ports
from modules.dalila_activities.contract import ZoneDocumentRef
from modules.dalila_data import contract as dalila_data
from modules.dalila_data.contract import Lot, Zone, ZoneDocument


def _zone(code):
    return Zone(code=code, visible=True, sanitized=False, location_status="missing", has_outline=False)


def _doc(doc_id, zone_code, doc_type="cahier", file_name="a.pdf", original_name="secret-original.pdf"):
    return ZoneDocument(id=doc_id, zone_code=zone_code, doc_type=doc_type, file_name=file_name,
                        original_name=original_name)


def _lot(lot_id, zone_code):
    return Lot(lot_id=lot_id, zone_code_raw="x", zone_code=zone_code, footprint_status="missing")


def _patch(monkeypatch, zones=(), docs=None, lots=None):
    docs = docs or {}
    lots = lots or {}
    monkeypatch.setattr(dalila_data, "get_zone", lambda code: next((z for z in zones if z.code == code), None))
    monkeypatch.setattr(dalila_data, "list_zones", lambda **kw: list(zones))
    monkeypatch.setattr(dalila_data, "zone_documents", lambda code: list(docs.get(code, [])))
    monkeypatch.setattr(dalila_data, "get_lot", lambda lot_id: lots.get(lot_id))


def test_directory_maps_zone_documents(monkeypatch):
    _patch(monkeypatch, [_zone(7)], {7: [_doc(1, 7, "Cahier des charges", "Zone 7 (final).pdf")]})
    assert ports.DalilaZoneDirectory().zone_documents(7) == [
        ZoneDocumentRef(id=1, zone_code=7, doc_type="Cahier des charges", file_name="Zone 7 (final).pdf")
    ]


def test_all_documents_spans_every_zone(monkeypatch):
    docs = {1: [_doc(10, 1), _doc(11, 1, "plan", "b.pdf")], 2: [_doc(20, 2, "cahier", "a.pdf")], 3: []}
    _patch(monkeypatch, [_zone(1), _zone(2), _zone(3)], docs)
    result = ports.DalilaZoneDirectory().all_documents()
    assert [(d.id, d.zone_code, d.doc_type, d.file_name) for d in result] == [
        (10, 1, "cahier", "a.pdf"), (11, 1, "plan", "b.pdf"), (20, 2, "cahier", "a.pdf")]


def test_directory_unknown_zone(monkeypatch):
    _patch(monkeypatch, [_zone(1)])
    directory = ports.DalilaZoneDirectory()
    assert directory.zone_exists(1) is True
    assert directory.zone_exists(99) is False


def test_lot_zone_and_unknown_lot(monkeypatch):
    _patch(monkeypatch, lots={5: _lot(5, 3), 6: _lot(6, None)})
    directory = ports.DalilaZoneDirectory()
    assert directory.lot_zone(5) == 3
    assert directory.lot_zone(6) is None  # zone withheld
    assert directory.lot_zone(404) is None


def test_directory_reads_only_the_contract_functions_it_needs(monkeypatch):
    import pytest
    _patch(monkeypatch, [_zone(1)], {1: [_doc(1, 1)]}, {5: _lot(5, 1)})
    for name in ("search_lots", "list_lots", "zone_indicators", "zone_services"):
        monkeypatch.setattr(dalila_data, name, lambda *a, **k: pytest.fail("unexpected read"))
    directory = ports.DalilaZoneDirectory()
    directory.zone_exists(1)
    directory.all_documents()
    directory.lot_zone(5)
    source = open(ports.__file__).read()
    assert "holder" not in source
    assert "original_name" not in source


def test_no_ocr_engine_reads_nothing():
    engine = ports.NoOcrEngine()
    assert engine.read_page(b"%PDF", "application/pdf", 1) is None
    assert engine.read_page(b"\xff\xd8", "image/jpeg", 1) is None


def test_unavailable_neighbours_returns_none():
    assert ports.UnavailableNeighbours().neighbours(1, 2) is None
