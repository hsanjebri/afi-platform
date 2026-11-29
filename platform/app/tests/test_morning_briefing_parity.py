"""The morning briefing's worst lot is the first critical line of the Director General synthesis (#88)."""
from datetime import date
from types import SimpleNamespace

import pytest

import kernel.config
from modules.proc_assistant import morning_briefing as mb
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.tests.helpers import lot
from modules.proc_drafts import synthesis
from modules.proc_or import contract as or_contract

AS_OF = date(2026, 12, 1)
SETTINGS = or_contract.ORSettings(n_runs=200, seed=42)


@pytest.fixture
def world(monkeypatch):
    tenders = [lot(1, "published", 1, opening=-120), lot(2, "published", 1, opening=-118)]
    monkeypatch.setattr(kernel.config, "get_settings", lambda: SimpleNamespace(today=lambda: AS_OF))
    monkeypatch.setattr("modules.proc_or.service.get_settings", lambda: SimpleNamespace(today=lambda: AS_OF))
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: tenders)
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "alerts_changed_on", lambda as_of: [])
    monkeypatch.setattr(or_contract, "save_all", lambda *a, **k: [])
    monkeypatch.setattr(synthesis, "OR_SETTINGS", SETTINGS)
    return SimpleNamespace(tenders=tenders)


def test_worst_equals_dg_synthesis_first_critical_line(world):
    facts = mb.gather_briefing_facts(AS_OF, settings=SETTINGS)
    fields = synthesis.build_fields(AS_OF)
    assert facts.worst is not None and fields["critical"]
    first = fields["critical"][0]
    assert facts.worst.lot_label == first["lot"]
    assert facts.worst.risk_display == first["risk_display"]
    assert facts.worst.j120.isoformat() == first["j120"]
