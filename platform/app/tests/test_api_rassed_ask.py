"""Ask the data over HTTP: the computed count, the risk gate, refusals without a number, and the access rule."""
import logging
from datetime import UTC, datetime

import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.insights.contract import ASK_MAX
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import TenderLocation
from modules.proc_contracts.tests.helpers import AS_OF, lot

ROUTE = "/dashboard/rassed/ask"
FR = "combien d'appels d'offres en retard à Sfax ?"
AR = "كم عدد طلبات العروض المتأخرة في صفاقس ؟"
OPEN = {"published", "opened", "under_evaluation", "evaluated", "at_commission", "approved_waiting_signature"}

# Late in Sfax: tenders 1 (two lots, Arabic text), 2 (French text) and 3 (validated location) -> 3.
# Not counted: 4 (Tunis), 5 (signed), 6 (not expired), 7 (not launched).
LOTS = [
    lot(1, "published", 1, opening=-130, object="Travaux ولاية صفاقس"),
    lot(1, "published", 2, opening=-130, object="Travaux ولاية صفاقس"),
    lot(2, "at_commission", opening=-200, object="Fourniture ولاية Sfax"),
    lot(3, "opened", opening=-150, object="Fourniture"),
    lot(4, "published", opening=-300, object="Fourniture ولاية تونس"),
    lot(5, "signed", opening=-300, signature_date=-100, object="Fourniture ولاية صفاقس"),
    lot(6, "published", opening=-5, object="Fourniture ولاية صفاقس"),
    lot(7, "not_launched", object="Fourniture ولاية صفاقس"),
]


def _client(monkeypatch, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    return client


def _use(monkeypatch):
    repo = InMemoryRepository(LOTS, [])
    repo.add_location(TenderLocation(n=3, zone=None, governorate="Sfax", validated_by="test",
                                     validated_at=datetime(2026, 11, 1, tzinfo=UTC)))
    monkeypatch.setattr(service, "repository", lambda: repo)
    return repo


def _direct_count(repo) -> int:
    """Distinct late tenders in Sfax, counted straight from the fixture lots as the API sees them."""
    return len({x.n for x in service.list_tenders(repo=repo)
                if x.status in OPEN and x.j120 and AS_OF > x.j120.date()
                and x.governorate in {"صفاقس", "Sfax"}})


@pytest.mark.parametrize("question", [FR, AR])
@pytest.mark.parametrize("roles", [["procurement_officer"], ["evaluation_member"]])
def test_done_when_route(monkeypatch, question, roles):
    repo = _use(monkeypatch)
    expected = _direct_count(repo)
    assert expected == 3
    r = _client(monkeypatch, roles).post(ROUTE, json={"question": question})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["value"]) == ("answered", expected)
    assert body["metric"]["id"] == "late_tenders"
    assert body["metric"]["definition_fr"] and body["metric"]["definition_ar"] and body["as_of"]
    assert body["filters"]["governorate"]["code"] == 20


def test_done_when_french_route(monkeypatch):
    repo = _use(monkeypatch)
    r = _client(monkeypatch, ["director_general"]).post(ROUTE, json={"question": FR})
    assert r.json()["value"] == _direct_count(repo)


def test_done_when_arabic_route(monkeypatch):
    repo = _use(monkeypatch)
    r = _client(monkeypatch, ["director_general"]).post(ROUTE, json={"question": AR})
    assert r.json()["value"] == _direct_count(repo)


def test_risk_metric_restricted_over_http(monkeypatch):
    _use(monkeypatch)
    r = _client(monkeypatch, ["evaluation_member"]).post(
        ROUTE, json={"question": "prévision d'achèvement à Sfax"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "restricted"
    assert body["value"] is None and body["forecast"] is None and body["lots"] is None
    assert "completion_forecast" not in {m["id"] for m in body["available_metrics"]}


def test_unknown_place_over_http_has_no_value(monkeypatch):
    _use(monkeypatch)
    r = _client(monkeypatch, ["procurement_officer"]).post(
        ROUTE, json={"question": "كم عدد طلبات العروض المتأخرة بباريس ؟"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "unknown_place"
    assert body["value"] is None and body["lots"] is None and body["forecast"] is None


def test_question_too_long_is_422_and_not_echoed(monkeypatch):
    _use(monkeypatch)
    question = "zorglub " * 100
    assert len(question) > ASK_MAX
    r = _client(monkeypatch, ["procurement_officer"]).post(ROUTE, json={"question": question})
    assert r.status_code == 422
    assert "zorglub" not in r.text


def test_empty_question_is_422(monkeypatch):
    _use(monkeypatch)
    assert _client(monkeypatch, ["procurement_officer"]).post(ROUTE, json={"question": ""}).status_code == 422


def test_role_outside_read_tenders_is_403(monkeypatch):
    _use(monkeypatch)
    assert _client(monkeypatch, ["legal_admin"]).post(ROUTE, json={"question": FR}).status_code == 403


def test_question_is_never_logged(monkeypatch, caplog):
    _use(monkeypatch)
    caplog.set_level(logging.DEBUG)
    _client(monkeypatch, ["procurement_officer"]).post(ROUTE, json={"question": "combien à Zorglub ?"})
    assert "Zorglub" not in caplog.text and "zorglub" not in caplog.text.lower()
