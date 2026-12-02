"""Commission minutes over HTTP (#89): the sample transcript is invented (« simulé »); lot 12 is a synthetic lot."""
import pytest

from app.api import app
from modules.audit import service as audit_service
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service as contracts_service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import lot
from modules.proc_drafts import service as drafts_service
from modules.proc_minutes.tests.minutes_helpers import SAMPLE

BODY = {"lot_ids": ["12"], "session_body": "evaluation", "held_on": "2026-11-26", "transcript": SAMPLE}


@pytest.fixture
def repo(monkeypatch):
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()
    r = InMemoryRepository([lot(12, "under_evaluation", opening=-98, sent_for_evaluation=-86)])
    monkeypatch.setattr(contracts_service, "repository", lambda: r)
    return r


def officer(monkeypatch, role="procurement_officer"):
    return signed_in_client(app, monkeypatch, [role])


def test_draft_records_nothing(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    r = client.post("/minutes/drafts", json=BODY)
    assert r.status_code == 201
    draft = r.json()
    assert (draft["kind"], draft["status"], draft["label"]) == ("commission_minutes", "pending", "projet à valider")
    assert [(p["step"], p["on"]) for p in draft["fields"]["proposed_steps"]] == [
        ("evaluation_report", "2026-11-25"), ("opening", "2026-09-01")]
    assert repo.events == [] and client.get("/lots/12/events").json() == []


def test_confirm_requires_actor_and_the_right_role(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    draft_id = client.post("/minutes/drafts", json=BODY).json()["id"]
    url = f"/minutes/drafts/{draft_id}/steps/0/confirm"
    anonymous = signed_in_client(app, monkeypatch, ["procurement_officer"])[0]
    anonymous.cookies.clear()
    assert anonymous.post(url).status_code == 401
    assert officer(monkeypatch, "director_general")[0].post(url).status_code == 403
    assert officer(monkeypatch, "finance")[0].post(url).status_code == 403
    assert repo.events == []


def test_confirm_records_event_under_the_session_user(monkeypatch, repo):
    client, user = officer(monkeypatch)
    draft_id = client.post("/minutes/drafts", json=BODY).json()["id"]
    r = client.post(f"/minutes/drafts/{draft_id}/steps/0/confirm")
    assert r.status_code == 200
    assert (r.json()["lot_id"], r.json()["step"], r.json()["on"], r.json()["recorded_by"]) == (
        "12", "evaluation_report", "2026-11-25", user.display_name)
    [event] = repo.events
    assert event.step == "evaluation_report" and repo.lots["12"].evaluation_report.date().isoformat() == "2026-11-25"
    again = client.post(f"/minutes/drafts/{draft_id}/steps/0/confirm")
    assert again.status_code == 409 and len(repo.events) == 1


def test_reject(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    draft_id = client.post("/minutes/drafts", json=BODY).json()["id"]
    r = client.post(f"/minutes/drafts/{draft_id}/steps/1/reject")
    assert r.status_code == 200
    assert [p["status"] for p in r.json()["fields"]["proposed_steps"]] == ["proposed", "rejected"]
    assert repo.events == []
    assert client.post(f"/minutes/drafts/{draft_id}/steps/9/reject").status_code == 409
    assert client.post("/minutes/drafts/999/steps/0/reject").status_code == 404


def test_audio_upload_refused_until_local_stt(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    r = client.post("/minutes/recordings", content=b"RIFF....WAVE", headers={"content-type": "audio/wav"})
    assert r.status_code == 501 and "transcription" in r.json()["detail"].lower()
    assert client.get("/drafts").json() == []              # nothing was stored


def test_body_cannot_choose_the_actor_and_lots_are_required(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    assert client.post("/minutes/drafts", json=BODY | {"created_by": "x"}).status_code == 422
    assert client.post("/minutes/drafts", json=BODY | {"lot_ids": []}).status_code == 422
    assert client.post("/minutes/drafts", json=BODY | {"transcript": ""}).status_code == 422


def test_the_confidential_draft_is_hidden_from_other_roles_and_downloadable_by_readers(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    draft_id = client.post("/minutes/drafts", json=BODY).json()["id"]
    assert client.get(f"/drafts/{draft_id}/document").status_code == 200
    other, _ = officer(monkeypatch, "finance")
    assert other.get(f"/drafts/{draft_id}").status_code == 403
    assert other.get(f"/drafts/{draft_id}/document").status_code == 403
    assert draft_id not in [d["id"] for d in other.get("/drafts").json()]
