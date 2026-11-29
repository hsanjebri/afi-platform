"""The Dalila Monday brief in the drafts queue (#40): the Dalila readers see it and only it; the procurement roles
keep their kinds and cannot read it; the role sets stay equal to the insights dashboard's."""
from datetime import UTC, datetime

import pytest

from app.access import DALILA_INSIGHT_READERS, POLICY, READ_TENDERS
from app.api import app
from modules.audit import service as audit_service
from modules.identity.testing import signed_in_client
from modules.proc_drafts import service as drafts_service
from modules.proc_drafts.contract import (
    DALILA_BRIEF_READER_ROLES, REQUIRED_FIELDS, DraftCalculation,
)

NOW = datetime(2030, 6, 19, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def stores():
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()


def _brief():
    fields = {name: None for name in REQUIRED_FIELDS["dalila_weekly_brief"]} | {
        "journey": [], "language": [], "channel": [], "demand_zones": [], "unmet_daily": [], "unanswered_days": [],
        "no_data": True, "iso_week": "2030-W25", "week_start": "2030-06-17", "window_from": "2030-06-10",
        "window_to": "2030-06-16", "as_of": "2030-06-19", "min_sessions": 5, "channel_status": "ok",
        "incentives_status": "not_collected", "observations": ""}
    return drafts_service.create_draft("dalila_weekly_brief", "dalila_weekly:2030-06-17:abc", "Note Dalila du lundi",
                                       fields, now=NOW, calculation=DraftCalculation(name="x", version="1"))


def _other():
    fields = {name: None for name in REQUIRED_FIELDS["weekly_brief"]} | {"observations": ""}
    return drafts_service.create_draft("weekly_brief", "weekly:2030-06-17:abc", "Note du lundi", fields, now=NOW)


def _client(monkeypatch, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    return client


def test_reader_roles_are_the_dalila_insight_readers():
    assert DALILA_BRIEF_READER_ROLES == DALILA_INSIGHT_READERS == {"dalila_admin", "afi_agent"}


@pytest.mark.parametrize("path", ["/drafts", "/drafts/{draft_id}", "/drafts/{draft_id}/document"])
def test_read_routes_admit_the_dalila_readers_and_keep_the_procurement_roles(path):
    assert POLICY[("GET", path)] == READ_TENDERS | DALILA_INSIGHT_READERS


@pytest.mark.parametrize("role", ["dalila_admin", "afi_agent"])
def test_dalila_reader_lists_and_reads_only_the_brief(monkeypatch, role):
    brief, other = _brief(), _other()
    client = _client(monkeypatch, role)
    listed = client.get("/drafts")
    assert listed.status_code == 200
    assert [d["id"] for d in listed.json()] == [brief.id]
    assert client.get(f"/drafts/{brief.id}").status_code == 200
    assert client.get(f"/drafts/{other.id}").status_code == 403
    assert client.get("/drafts", params={"kind": "weekly_brief"}).status_code == 403


def test_dalila_reader_downloads_the_brief_document(monkeypatch):
    brief = _brief()
    r = _client(monkeypatch, "afi_agent").get(f"/drafts/{brief.id}/document")
    assert r.status_code == 200 and "dalila_weekly_brief" in r.headers["content-disposition"]


@pytest.mark.parametrize("role", sorted(READ_TENDERS))
def test_procurement_roles_cannot_read_the_dalila_brief(monkeypatch, role):
    brief, other = _brief(), _other()
    client = _client(monkeypatch, role)
    assert client.get(f"/drafts/{brief.id}").status_code == 403
    assert client.get(f"/drafts/{brief.id}/document").status_code == 403
    assert brief.id not in [d["id"] for d in client.get("/drafts").json()]
    if role in {"procurement_officer", "committee_secretariat", "director_general"}:
        assert other.id in [d["id"] for d in client.get("/drafts").json()]


def test_dalila_readers_cannot_create_edit_or_decide():
    for method, path in [("POST", "/drafts/{draft_id}/edit"), ("POST", "/drafts/{draft_id}/validate"),
                         ("POST", "/drafts/{draft_id}/discard"), ("POST", "/drafts/dg-syntheses")]:
        assert not POLICY[(method, path)] & DALILA_INSIGHT_READERS
