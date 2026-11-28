"""GET /dalila/study through the real app with a fake source: public, deterministic, one 404 body, no leak."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.dalila_study import service
from modules.dalila_study.contract import MAX_LOT_ID, MAX_ZONE_CODE
from modules.dalila_study.labels import LABELS
from modules.dalila_study.tests import fakes
from modules.dalila_study.tests.pdf_text import arabic_share, extract_text, normalise
from modules.guards.contract import GuardsUnavailable

URL = "/dalila/study"


@pytest.fixture
def source():
    fake = fakes.FakeSource()
    with service.use_source(fake):
        yield fake


@pytest.fixture
def client():
    return TestClient(app)


def test_public_without_session(client, source):
    response = client.get(URL, params={"zone_code": 7, "lang": "fr"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-")
    assert response.headers["content-disposition"] == 'attachment; filename="etude-projet-zone-7-fr.pdf"'


def test_lot_subject_file_name(client, source):
    response = client.get(URL, params={"lot_id": 101, "lang": "en"})
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="etude-projet-lot-101-en.pdf"'


@pytest.mark.parametrize("lang", ["fr", "ar", "en"])
def test_each_language(client, source, lang):
    response = client.get(URL, params={"zone_code": 7, "lang": lang})
    assert response.status_code == 200
    text = extract_text(response.content)
    assert (arabic_share(text) > 0.3) == (lang == "ar")


def test_same_query_same_bytes(client, source):
    params = {"zone_code": 7, "lang": "ar", "requested_area": 500}
    assert client.get(URL, params=params).content == client.get(URL, params=params).content


def test_not_found_body_is_the_same_for_hidden_and_unknown(client):
    hidden = fakes.FakeSource(zones=[fakes.zone(7, visible=False)])
    with service.use_source(hidden):
        first = client.get(URL, params={"zone_code": 7, "lang": "fr"})
    with service.use_source(fakes.FakeSource()):
        second = client.get(URL, params={"zone_code": 12345, "lang": "fr"})
        third = client.get(URL, params={"lot_id": 999, "lang": "fr"})
    assert first.status_code == second.status_code == third.status_code == 404
    assert first.content == second.content == third.content
    assert first.json() == {"reason": "not_found"}


@pytest.mark.parametrize("reason", ["not_imported", "data_changed", "not_migrated", "guards_unavailable"])
def test_unavailable_503(client, monkeypatch, reason):
    fake = fakes.FakeSource()
    if reason == "not_imported":
        fake.imported = None
    elif reason == "data_changed":
        fake.ranking = fakes.ranking_result(data_version_=fakes.data_version(run_id="other-run"))
    elif reason == "not_migrated":
        fake.raises = {"last_import": RuntimeError("schema dalila_data is not migrated; run it")}
    else:
        def refuse(text, known_names=None):
            raise GuardsUnavailable("down")

        monkeypatch.setattr(service, "redact_personal_data", refuse)
    with service.use_source(fake):
        response = client.get(URL, params={"zone_code": 7, "lang": "fr"})
    assert response.status_code == 503 and response.json() == {"reason": reason}


@pytest.mark.parametrize("params", [
    {"lang": "fr"}, {"lang": "fr", "lot_id": 101, "zone_code": 7}, {"lot_id": 101}, {"lang": "de", "zone_code": 7},
    {"lang": "", "zone_code": 7}])
def test_both_or_no_subject_is_422(client, source, params):
    assert client.get(URL, params=params).status_code == 422
    assert source.calls == []


def test_bad_lang_is_422(client, source):
    assert client.get(URL, params={"zone_code": 7, "lang": "es"}).status_code == 422


def test_invalid_request_body(client, source):
    response = client.get(URL, params={"lang": "fr"})
    assert response.status_code == 422 and response.json() == {"reason": "invalid_request"}


@pytest.mark.parametrize("params", [
    {"lot_id": MAX_LOT_ID + 1}, {"zone_code": MAX_ZONE_CODE + 1}, {"zone_code": -1}, {"lot_id": -1}])
def test_id_over_max_is_422(client, source, params):
    response = client.get(URL, params={**params, "lang": "fr"})
    assert response.status_code == 422 and response.json() == {"reason": "invalid_request"}
    assert source.calls == []


def test_id_at_max_is_accepted(client, source):
    assert client.get(URL, params={"lot_id": MAX_LOT_ID, "lang": "fr"}).status_code == 404
    assert client.get(URL, params={"zone_code": MAX_ZONE_CODE, "lang": "fr"}).status_code == 404
    assert "get_lot" in source.names


def test_large_zone_code_is_accepted(client, source):
    response = client.get(URL, params={"zone_code": MAX_LOT_ID + 1, "lang": "fr"})
    assert response.status_code == 404 and response.json() == {"reason": "not_found"}
    assert source.names == ["last_import", "list_zones"]


def test_large_zone_code_that_exists_gives_a_pdf(client):
    code = MAX_LOT_ID + 1
    fake = fakes.FakeSource(zones=[fakes.zone(code)], zone_sheets={code: fakes.zone_sheet(code=code)})
    with service.use_source(fake):
        response = client.get(URL, params={"zone_code": code, "lang": "en"})
    assert response.status_code == 200 and response.content.startswith(b"%PDF-")


@pytest.mark.parametrize("value", [0, -5])
def test_requested_area_zero_is_422(client, source, value):
    response = client.get(URL, params={"zone_code": 7, "lang": "fr", "requested_area": value})
    assert response.status_code == 422 and response.json() == {"reason": "invalid_request"}


@pytest.mark.parametrize("lang", ["fr", "ar", "en"])
def test_no_leak_in_pdf(client, source, lang):
    for params in ({"zone_code": 7}, {"lot_id": 101}):
        content = client.get(URL, params={**params, "lang": lang, "requested_area": 500}).content
        text = extract_text(content)
        for secret in (fakes.SENTINEL, str(fakes.PRICE), str(fakes.RAW_CODE)):
            assert secret not in text
            assert secret.encode() not in content


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_personal_data_in_name_not_in_pdf(client, lang):
    address = "invented.person@example.test"
    fake = fakes.FakeSource(zone_sheets={7: fakes.zone_sheet(name_fr=f"Zone {address}")})
    with service.use_source(fake):
        response = client.get(URL, params={"zone_code": 7, "lang": lang})
    text = normalise(extract_text(response.content))
    assert response.status_code == 200
    assert "Zone 7" in text
    assert address not in text and "example.test" not in text
    assert address.encode() not in response.content


def test_personal_data_in_arabic_name_not_in_pdf(client):
    identifier = "12345678"
    fake = fakes.FakeSource(zone_sheets={7: fakes.zone_sheet(name_fr=None, name_ar=f"منطقة الاختبار {identifier}")})
    with service.use_source(fake):
        response = client.get(URL, params={"zone_code": 7, "lang": "ar"})
    assert response.status_code == 200
    text = normalise(extract_text(response.content))
    assert identifier not in text and identifier.encode() not in response.content
    assert LABELS["name_masked"]["ar"] in text


def test_non_integer_zone_code_is_422_without_echo(client, source):
    response = client.get(URL, params={"zone_code": "abc", "lang": "fr"})
    assert response.status_code == 422
    assert "abc" not in response.text
    assert source.calls == []


def test_post_is_not_allowed(client, source):
    assert client.post(URL, params={"zone_code": 7, "lang": "fr"}).status_code == 405
