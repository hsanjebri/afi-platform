"""New alerts of the morning briefing (#88): the day's history rows, never every unacknowledged alert."""
from datetime import datetime

from modules.proc_assistant import morning_briefing as mb
from modules.proc_assistant.tests.morning_helpers import AS_OF
from modules.proc_contracts import contract as contracts


def stored(alert_id: int, lot_id: str = "11.2"):
    n = int(lot_id.split(".")[0])
    return contracts.StoredAlert(
        id=alert_id, alert_key=f"{lot_id}:j120", lot_id=lot_id, n=n, milestone="j120", level="due",
        due=AS_OF, days_left=0, rule_id="rule_x", kind="contractual", rule_status="active", source="Source fictive",
        message="AO 11, lot 2 : J120.", audience=["director_general"], status="new",
        first_raised_at=datetime.combine(AS_OF, datetime.min.time()),
        last_seen_at=datetime.combine(AS_OF, datetime.min.time()))


def change(alert_id: int) -> contracts.AlertChange:
    alert = stored(alert_id)
    return contracts.AlertChange(alert=alert, action="raised", at=datetime.combine(AS_OF, datetime.min.time()))


def test_facts_use_alerts_changed_on_not_status_new(monkeypatch):
    read = []

    def list_stored_alerts(*args, **kwargs):
        read.append(1)
        return [stored(k) for k in range(5)]      # five old unacknowledged alerts, none changed today

    monkeypatch.setattr(contracts, "alerts_changed_on", lambda as_of: [change(1), change(2)])
    monkeypatch.setattr(contracts, "list_stored_alerts", list_stored_alerts)
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "snapshot_as_of", lambda lots, as_of: lots)
    facts = mb.gather_briefing_facts(AS_OF)
    text = mb.compose_morning_briefing(facts).text
    assert len(facts.new_alerts) == 2
    assert "2 nouvelles alertes" in text
    assert read == []
