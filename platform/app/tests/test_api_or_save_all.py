"""GET /or/save reads the facts at the platform's facts date, never at the server's own date (#280)."""
from datetime import date

import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_or.adapters import http as or_http


@pytest.fixture
def client(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    return client


def test_get_save_all_passes_facts_date(client, monkeypatch):
    seen = {}

    def fake_save_all(threshold=0.5, settings=None, *, as_of=None):
        seen.update(threshold=threshold, as_of=as_of)
        return []

    monkeypatch.setattr(or_http, "save_all", fake_save_all)
    monkeypatch.setattr(or_http.clock, "facts_date", lambda now=None: date(2031, 3, 4))
    assert client.get("/or/save", params={"threshold": 0.7}).json() == []
    assert seen == {"threshold": 0.7, "as_of": date(2031, 3, 4)}
