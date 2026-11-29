"""The morning briefing on screen (#88): Director General only, text from the code, audio held in memory and never
cached. The contract is stubbed: no database, no speech service."""
from datetime import date

import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_assistant import contract as assistant
from modules.proc_assistant.contract import BriefingAudio, MorningBriefing, MorningBriefingFacts

DAY = date(2026, 11, 29)


@pytest.fixture
def briefing(monkeypatch):
    facts = MorningBriefingFacts(as_of=DAY, critical_total=2)
    monkeypatch.setattr(assistant, "gather_briefing_facts", lambda as_of=None, **_: facts)
    monkeypatch.setattr(assistant, "compose_morning_briefing", lambda f: MorningBriefing(
        as_of=f.as_of, text="Bonjour. Deux lots sont critiques.", facts=f, est_seconds=4))


def test_director_general_reads_the_text(monkeypatch, briefing):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    r = client.get("/assistant/morning-briefing")
    assert r.status_code == 200
    body = r.json()
    assert body["text"].startswith("Bonjour") and body["facts"]["critical_total"] == 2
    assert "grounding_facts" not in body


@pytest.mark.parametrize("role", ["procurement_officer", "evaluation_member", "finance"])
def test_other_roles_are_refused(monkeypatch, briefing, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.get("/assistant/morning-briefing").status_code == 403
    assert client.get("/assistant/morning-briefing/audio").status_code == 403


def test_audio_is_sent_and_not_cached(monkeypatch, briefing):
    monkeypatch.setattr(assistant, "speak_morning_briefing", lambda b: (
        BriefingAudio(audio=b"RIFF....", mime_type="audio/wav", duration_ms=58_000, duration_ok=True), "spoken"))
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    r = client.get("/assistant/morning-briefing/audio")
    assert r.status_code == 200 and r.content == b"RIFF...."
    assert r.headers["content-type"] == "audio/wav" and r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("status", ["refused", "no_voice", "failed"])
def test_no_audio_is_a_503(monkeypatch, briefing, status):
    monkeypatch.setattr(assistant, "speak_morning_briefing", lambda b: (None, status))
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert client.get("/assistant/morning-briefing/audio").status_code == 503
