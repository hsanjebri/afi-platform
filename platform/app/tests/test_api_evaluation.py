"""The evaluation table over HTTP (#60): synthetic lots and fictitious offers, memory store."""
import pytest

from app.access import EVALUATION_READERS, POLICY
from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.tests.record_helpers import LOT, bid, record, repo_with, signed_lot

URL = f"/lots/{LOT}/evaluation"


@pytest.fixture
def repo(monkeypatch):
    r = repo_with(signed_lot().model_copy(update={"awardee": "Attributaire Fictif SARL"}))
    record(r, bid(bidder="Entreprise A", amount="95000.000"))
    record(r, bid(bidder="Entreprise B", amount="100000.500"))
    monkeypatch.setattr(service, "repository", lambda: r)
    return r


def test_committee_member_reads_the_table(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["evaluation_member"])
    r = client.get(URL)
    assert r.status_code == 200
    body = r.json()
    assert [o["bidder"] for o in body["offers"]] == ["Entreprise A", "Entreprise B"]
    assert [o["amount_excl_vat"] for o in body["offers"]] == ["95000.000", "100000.500"]


def test_unknown_lot_404(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["evaluation_member"])
    assert client.get("/lots/999/evaluation").status_code == 404


@pytest.mark.parametrize("role", ["technical", "finance"])
def test_technical_and_finance_refused(monkeypatch, repo, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.get(URL).status_code == 403


def test_no_session_401(repo):
    from fastapi.testclient import TestClient
    assert TestClient(app).get(URL).status_code == 401


def test_response_has_no_awardee(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["evaluation_member"])
    r = client.get(URL)
    assert r.status_code == 200
    assert "Attributaire Fictif" not in r.text and "awardee" not in r.json()


def test_policy_row():
    assert POLICY[("GET", "/lots/{lot_id}/evaluation")] == EVALUATION_READERS


def test_invalid_catalogue_section_503(monkeypatch, repo):
    from modules.proc_evaluation import service as evaluation_service

    def broken():
        raise ValueError("section evaluation_screening invalide")
    monkeypatch.setattr(evaluation_service.rules, "evaluation_screening", broken)
    client, _ = signed_in_client(app, monkeypatch, ["evaluation_member"])
    r = client.get(URL)
    assert r.status_code == 503
    assert r.json()["detail"] == "paramètres de dépistage du catalogue invalides"


def test_web_readers_equal_server_readers():
    import re
    from pathlib import Path
    ts = Path(__file__).resolve().parents[3] / "web" / "lib" / "evaluation.ts"
    if not ts.is_file():
        pytest.skip("web/ is not in this checkout (the Docker image excludes it)")
    block = re.search(r"EVALUATION_READERS[^=]*=\s*\[(.*?)\]", ts.read_text(encoding="utf-8"), re.S)
    assert block, "EVALUATION_READERS array not found in web/lib/evaluation.ts"
    assert set(re.findall(r'"([^"]+)"', block.group(1))) == set(EVALUATION_READERS)
