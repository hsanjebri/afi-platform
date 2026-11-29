"""The reminder letter says "à confirmer" while the alert's rule is unconfirmed, and only then."""
from datetime import UTC, date, datetime

import pytest

from modules.proc_drafts import service
from modules.proc_drafts.adapters.memory import MemoryDraftStore

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)


def _alert(**over):
    from modules.proc_contracts import contract as contracts
    fields = dict(
        id=7, alert_key="12.1:payment_order:e3", lot_id="12.1", n=12, milestone="payment_order", level="due",
        due=date(2026, 12, 5), days_left=0, rule_id="payment_order", kind="legal", rule_status="to_confirm",
        source="Art. 103", message="…", audience=["procurement_officer"], status="new",
        first_raised_at=NOW, last_seen_at=NOW)
    fields.update(over)
    return contracts.StoredAlert(**fields)


@pytest.fixture(autouse=True)
def audit_trail(monkeypatch):
    from modules.audit import contract as audit
    monkeypatch.setattr(audit, "record", lambda event: event)


def _draft(monkeypatch, alert):
    from modules.proc_contracts import contract as contracts
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [alert])
    return service.reminder_from_alert(alert.id, store=MemoryDraftStore())


def test_reminder_letter_rule_kind_says_to_confirm(monkeypatch):
    d = _draft(monkeypatch, _alert())
    assert d.fields["rule_kind"].endswith("à confirmer")
    assert d.fields["rule_kind"] == "légal, à confirmer"
    assert d.fields["milestone_label"] == "ordonnancement du paiement (art. 103)"


def test_reminder_letter_of_an_active_rule_is_unqualified(monkeypatch):
    d = _draft(monkeypatch, _alert(rule_status="active"))
    assert d.fields["rule_kind"] == "légal"


def test_seven_labels_are_identical_in_both_tables():
    from modules.proc_drafts import synthesis
    keys = ["works_statement_acceptance", "supplies_services_acceptance", "payment_refusal_notice", "payment_order",
            "payment_by_accountant", "final_settlement_submission", "final_settlement_review"]
    for k in keys:
        assert synthesis.MILESTONE_FR[k] == service.MILESTONE_LABEL[k]
