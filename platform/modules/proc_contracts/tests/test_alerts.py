from datetime import date, timedelta

import pytest

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import list_alerts as list_alerts_public
from modules.proc_contracts.service import list_alerts, lot_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot


def levels(alerts):
    return [(a.milestone, a.level, a.days_left) for a in alerts]


def test_j120_ladder_on_one_lot():
    # opening chosen so J120 is in 3 days -> reminder; nothing else in window
    t = lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100)
    assert levels(lot_alerts(t, AS_OF)) == [("j120", "reminder", 3)]
    assert levels(lot_alerts(t, AS_OF + timedelta(days=3))) == [("j120", "due", 0)]
    assert levels(lot_alerts(t, AS_OF + timedelta(days=8))) == [("j120", "overdue", -5)]
    assert levels(lot_alerts(t, AS_OF + timedelta(days=9))) == [("j120", "escalation", -6)]


def test_checkpoints_remind_then_go_quiet():
    t = lot(1, "opened", opening=-58)          # J60 in 3 days (opening + 61)
    assert levels(lot_alerts(t, AS_OF)) == [("j60", "reminder", 3)]
    assert levels(lot_alerts(t, AS_OF + timedelta(days=3))) == [("j60", "due", 0)]
    assert lot_alerts(t, AS_OF + timedelta(days=4)) == []   # passed checkpoint: no overdue


@pytest.mark.parametrize("status", ["signed", "unsuccessful", "not_launched"])
def test_closed_lots_have_no_alerts(status):
    assert lot_alerts(lot(1, status, opening=-200), AS_OF) == []


def test_article_72_commission_opinion():
    t = lot(1, "at_commission", opening=-60, sent_for_evaluation=-55, evaluation_report=-30,
            commission_submission=-23)              # due = submission + 20 = 3 days ago
    a = [x for x in lot_alerts(t, AS_OF) if x.milestone == "control_commission_opinion"]
    assert len(a) == 1 and a[0].level == "overdue" and a[0].days_left == -3
    assert a[0].kind == "legal" and a[0].rule_status == "to_confirm" and a[0].source == "Art. 72"
    assert "trigger_is_commission_submission" in a[0].flags
    with_opinion = t.model_copy(update={"commission_opinion": "Approuvé"})
    assert not [x for x in lot_alerts(with_opinion, AS_OF) if x.milestone == "control_commission_opinion"]


def test_alert_fields_and_french_messages():
    t = lot(11, "under_evaluation", lot_index=2, opening=-130, sent_for_evaluation=-100)
    (a,) = lot_alerts(t, AS_OF)
    assert a.lot_label == "AO 11, lot 2" and a.level == "escalation" and a.days_left == -9
    assert a.message == ("AO 11, lot 2 : validité des offres expirée depuis 9 jours (J120 le 18/11/2026), "
                         "contrat non signé — à remonter à la Direction générale.")
    assert a.audience == ["director_general"] and a.kind == "contractual" and a.rule_status == "active"
    assert "validity_to_confirm_per_tender" in a.flags and "escalation_after_days_assumed" in a.flags
    soon = lot(12, "under_evaluation", opening=1 - 121, sent_for_evaluation=-90)
    assert lot_alerts(soon, AS_OF)[0].message == (
        "AO 12 : J120 dans 1 jour (28/11/2026), fin de validité des offres.")


def test_list_alerts_sorted_and_filtered():
    repo = InMemoryRepository([
        lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100),   # reminder
        lot(2, "approved_waiting_signature", opening=-150, board_date=-40),      # escalation
        lot(3, "opened", opening=-61),                                           # J60 due
    ])
    got = list_alerts(AS_OF, repo=repo)
    assert [(a.n, a.level) for a in got] == [(2, "escalation"), (3, "due"), (1, "reminder")]
    assert [a.n for a in list_alerts(AS_OF, levels=["reminder"], repo=repo)] == [1]
    assert [a.n for a in list_alerts(AS_OF, n=3, repo=repo)] == [3]


# ---- real AFI data (JSON source) ---------------------------------------------
@pytest.mark.afi_data
def test_real_data_alerts_on_27_november():
    got = list_alerts_public(date(2026, 11, 27))
    esc = sorted(a.lot_id for a in got if a.level == "escalation")
    assert esc == sorted(["1", "2", "3", "4.1", "4.2", "4.4", "4.8", "4.10", "5", "6", "7", "8"])
    assert all(a.milestone == "j120" for a in got if a.level == "escalation")
    assert [(a.lot_id, a.milestone) for a in got if a.level == "due"] == [("15.1", "j90")]
    assert not [a for a in got if a.n == 10]      # J120 in 6 days: outside the 5-day window


@pytest.mark.afi_data
def test_real_data_tender_10_reminder_from_28_november():
    (a,) = list_alerts_public(date(2026, 11, 28), n=10)
    assert (a.milestone, a.level, a.days_left) == ("j120", "reminder", 5)
