"""Execution alerts in the assistant: stored id by `alert_key`, three-language labels, "à confirmer" in the briefing.
Every lot and date here is invented."""
from datetime import date, datetime

import pytest

from modules.proc_assistant import labels, morning_briefing as mb, tools
from modules.proc_assistant.contract import BriefingAlert
from modules.proc_assistant.tests.morning_helpers import facts
from modules.proc_contracts import contract as contracts

DUE = date(2026, 12, 20)
SEVEN = ["works_statement_acceptance", "supplies_services_acceptance", "payment_refusal_notice", "payment_order",
         "payment_by_accountant", "final_settlement_submission", "final_settlement_review"]


def execution_alert(milestone="payment_order", trigger_entry=41, rule_status="to_confirm") -> contracts.Alert:
    return contracts.Alert(lot_id="11.2", n=11, lot_label="AO 11, lot 2", milestone=milestone, due=DUE, days_left=5,
                           level="reminder", rule_id=milestone, kind="legal", rule_status=rule_status,
                           source="Art. 103", audience=[], message="m", trigger_entry=trigger_entry)


def stored_of(alert: contracts.Alert, id_: int, key: str) -> contracts.StoredAlert:
    return contracts.StoredAlert(
        id=id_, alert_key=key, lot_id=alert.lot_id, n=alert.n, milestone=alert.milestone, level=alert.level,
        due=alert.due, days_left=alert.days_left, rule_id=alert.rule_id, kind=alert.kind,
        rule_status=alert.rule_status, source="s", message="m", audience=[], status="new",
        first_raised_at=datetime(2026, 11, 1), last_seen_at=datetime(2026, 11, 2))


def test_current_alerts_shows_the_stored_id_of_an_execution_alert(monkeypatch):
    first, second = execution_alert(trigger_entry=41), execution_alert(trigger_entry=57)
    key1, key2 = contracts.alert_key(first), contracts.alert_key(second)
    assert key1.endswith(":e41") and key2.endswith(":e57")
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [first, second])
    monkeypatch.setattr(contracts, "list_stored_alerts",
                        lambda *a, **k: [stored_of(first, 7, key1), stored_of(second, 8, key2)])
    lines = [i.line for i in tools.current_alerts(language="fr").items]
    assert lines[0].endswith("alerte 7") and lines[1].endswith("alerte 8")


@pytest.mark.parametrize("language,needle", [("fr", "ordonnancement du paiement (art. 103)"),
                                             ("ar", "الإذن بالدفع (الفصل 103)"),
                                             ("en", "payment order (art. 103)")])
def test_alert_line_labels_execution_milestone_in_three_languages(language, needle):
    line = tools._alert_line(execution_alert(), None, language)
    assert needle in line
    assert labels.TO_CONFIRM[language] in line


def test_seven_milestones_have_the_three_languages():
    for key in SEVEN:
        assert all(labels.MILESTONE[key][lang].strip() for lang in ("fr", "ar", "en")), key


def briefing_alert(rule_status: str, milestone: str) -> BriefingAlert:
    return BriefingAlert(lot_label="AO 11, lot 2", milestone=milestone, level="reminder", action="raised",
                         due=DUE, days_left=5, kind="legal", rule_status=rule_status)


def test_briefing_names_to_confirm():
    unconfirmed = mb.compose_morning_briefing(
        facts(new_alerts=[briefing_alert("to_confirm", labels.MILESTONE["payment_order"]["fr"])]))
    assert "ordonnancement du paiement (art. 103) (à confirmer)" in unconfirmed.text
    active = mb.compose_morning_briefing(facts(new_alerts=[briefing_alert("active", "J120")]))
    assert "à confirmer" not in active.text


def test_alert_of_keeps_the_rule_status():
    change = contracts.AlertChange(alert=stored_of(execution_alert(), 3, "k"), action="raised",
                                   at=datetime(2026, 11, 2))
    got = mb._alert_of(change)
    assert got.rule_status == "to_confirm"
    assert got.milestone == labels.MILESTONE["payment_order"]["fr"]
