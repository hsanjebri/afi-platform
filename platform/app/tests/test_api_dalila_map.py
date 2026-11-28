"""The Dalila map routes (#198) on the synthetic import, in a migrated temporary database, over HTTP."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from kernel import migrations
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.dalila_data import contract as data
from modules.dalila_tools import contract
from modules.identity.testing import signed_in_client

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

ZONE = 1
HIDDEN = 2
READER = "afi_agent"
PATHS = ["/dalila/zones", f"/dalila/zones/{ZONE}", f"/dalila/zones/{ZONE}/lots", "/dalila/lots/1"]
HOLDER_WORDS = {"holder", "promoter", "project", "file_ref", "contract_ref", "session_id", "promoteur_id",
                "promoter_id", "question", "answer", "file_name", "lot_holders"}
# free-text values only a holder table or a conversation table carries; zone and lot names are not listed
SENTINELS = ("promoteur SYNTH-SENTINEL", "dossier SYNTH-SENTINEL", "contrat SYNTH-SENTINEL",
             "projet SYNTH-SENTINEL", "session SYNTH-SENTINEL")


@pytest.fixture(scope="module")
def world():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            report = data.load_synthetic(engine)
        finally:
            engine.dispose()
        with configured_database(url):
            yield report


@pytest.fixture
def client(world, monkeypatch):
    return signed_in_client(app, monkeypatch, [READER])[0]


def _keys(body):
    if isinstance(body, dict):
        for key, value in body.items():
            yield key
            yield from _keys(value)
    elif isinstance(body, list):
        for item in body:
            yield from _keys(item)


def assert_no_leak(body, text):
    """No field of a holder or conversation table, and none of their free text, in one answer."""
    bad = {key for key in _keys(body) if key.lower() in HOLDER_WORDS}
    assert not bad, bad
    found = [sentinel for sentinel in SENTINELS if sentinel in text]
    assert not found, found


# ---- zones ------------------------------------------------------------------------------------------------------

def test_zones_lists_visible_zones_with_centre_status(client, world):
    response = client.get("/dalila/zones")
    assert response.status_code == 200
    body = response.json()
    assert [zone["code"] for zone in body["zones"]] == [1, 3, 4, 5, 7, 8]
    by_code = {zone["code"]: zone for zone in body["zones"]}
    assert HIDDEN not in by_code
    assert by_code[1]["centre"] == {"lon": 1.0, "lat": 1.0} and by_code[1]["centre_status"] == "ok"
    assert (by_code[3]["centre"], by_code[3]["centre_status"]) == (None, "missing")
    assert (by_code[4]["centre"], by_code[4]["centre_status"]) == (None, "unparsable")
    assert body["data_version"]["run_id"] == world.run_id


def test_unknown_zone_is_404(client):
    for path in ("/dalila/zones/999", "/dalila/zones/999/lots"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert response.json() == {"detail": {"reason": "not_found"}}


def test_hidden_zone_is_404(client):
    for path in (f"/dalila/zones/{HIDDEN}", f"/dalila/zones/{HIDDEN}/lots"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert response.json() == {"detail": {"reason": "zone_hidden"}}
    assert HIDDEN not in [zone["code"] for zone in client.get("/dalila/zones").json()["zones"]]


def test_zone_one_lots_and_orphan_footprint(client):
    response = client.get(f"/dalila/zones/{ZONE}/lots")
    assert response.status_code == 200
    body = response.json()
    assert body["zone_code"] == ZONE
    lots = {lot["lot_id"]: lot for lot in body["lots"]}
    assert sorted(lots) == [1, 2, 7, 8, 9, 10, 11, 12]
    assert [len(lots[lot_id]["footprints"]) for lot_id in (1, 2, 11, 12)] == [1, 1, 0, 0]
    assert [lot["state_code"] for lot in body["lots"]] == [2] * 8
    assert all(lot["code_meanings"] == "undocumented" for lot in body["lots"])
    assert [(footprint["sources"][0]["table"], footprint["sources"][0]["value"])
            for footprint in lots[1]["footprints"]] == [("lot_footprints", "A1")]
    assert len(body["unmatched_footprints"]) == 1
    assert body["unmatched_footprints"][0]["sources"][0]["value"] == "5"
    assert sum(len(lot["footprints"]) for lot in body["lots"]) + len(body["unmatched_footprints"]) == 7


def test_zone_map_outline_and_sheet(client):
    response = client.get(f"/dalila/zones/{ZONE}")
    assert response.status_code == 200
    body = response.json()
    assert body["outline"]["status"] == "ok"
    assert body["outline"]["geometry"]["type"] == "MultiPolygon"
    assert body["sheet"]["code"] == ZONE and body["sheet"]["data_version"] == body["data_version"]
    assert client.get("/dalila/zones/4").json()["outline"] is None


# ---- lots -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("lot_id", "reason"), [
    (999, "not_found"), (3, "zone_withheld"), (5, "zone_withheld"), (6, "zone_withheld"), (4, "zone_unknown"),
])
def test_lot_refusals(client, lot_id, reason):
    response = client.get(f"/dalila/lots/{lot_id}")
    assert response.status_code == 404, lot_id
    assert response.json() == {"detail": {"reason": reason}}


def test_lot_detail_scope_and_version(client):
    response = client.get("/dalila/lots/1")
    assert response.status_code == 200
    body = response.json()
    assert body["sheet"]["lot"]["lot_id"] == 1
    assert body["proximity"]["subject_kind"] == "lot" and body["proximity"]["subject_id"] == 1
    assert body["proximity"]["scope"] == "zone" and body["proximity"]["zone_code"] == ZONE
    assert body["data_version"] == body["sheet"]["data_version"] == body["proximity"]["data_version"]


@pytest.mark.parametrize("path", ["/dalila/lots/abc", "/dalila/zones/x", "/dalila/zones/x/lots"])
def test_non_integer_ids_are_422(client, path):
    assert client.get(path).status_code == 422


# ---- errors, roles and leaks ------------------------------------------------------------------------------------

@pytest.mark.parametrize(("path", "name"), [
    ("/dalila/zones", "zone_markers"),
    (f"/dalila/zones/{ZONE}", "zone_map"),
    (f"/dalila/zones/{ZONE}/lots", "zone_lots"),
    ("/dalila/lots/1", "lot_detail"),
])
def test_data_changed_gives_503(client, monkeypatch, path, name):
    def changed(**_kwargs):
        raise contract.DataChanged("the Dalila data changed twice while reading")

    monkeypatch.setattr(contract, name, changed)
    response = client.get(path)
    assert response.status_code == 503, path
    assert response.json() == {"detail": {"reason": "data_changed"}}


def test_no_import_gives_503(monkeypatch):
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)  # migrated, never imported
        finally:
            engine.dispose()
        with configured_database(url):
            client = signed_in_client(app, monkeypatch, [READER])[0]
            for path in PATHS:
                response = client.get(path)
                assert response.status_code == 503, path
                assert response.json() == {"detail": {"reason": "data_not_imported"}}


def test_roles_outside_readers_refused(world, monkeypatch):
    client = signed_in_client(app, monkeypatch, ["procurement_officer"])[0]
    for path in PATHS:
        assert client.get(path).status_code == 403, path
    anonymous = TestClient(app)
    for path in PATHS:
        assert anonymous.get(path).status_code == 401, path


def test_no_personal_field_or_value_leaks(client):
    for path in PATHS:
        response = client.get(path)
        assert response.status_code == 200, path
        assert_no_leak(response.json(), response.text)


def test_leak_check_bites():
    with pytest.raises(AssertionError):
        assert_no_leak({"lot_holders": []}, "{}")
    with pytest.raises(AssertionError):
        assert_no_leak({"zones": []}, '{"name": "promoteur SYNTH-SENTINEL"}')
