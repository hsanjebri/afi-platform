from datetime import date, timedelta

import pytest

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import list_alerts as list_alerts_public
from kernel.results import RuleResult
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


# ---- legal 120 days beside J120, gated on citation -------------------------------
def open_gate(monkeypatch, flags=("stub_flag",)):
    def stub(opening, cat=None):
        return RuleResult(
            rule_id="offer_validity_legal_120", value=opening.date() + timedelta(days=120), unit="date",
            formula="opening + 120 days (calendar)", source="synthetic", kind="legal", status="active",
            flags=list(flags), details={"article": "X", "version": "v-test", "citable": True})
    monkeypatch.setattr("modules.proc_contracts.service.rules.legal_offer_validity", stub)


def test_gate_closed_by_default():
    t = lot(12, "under_evaluation", opening=1 - 121, sent_for_evaluation=-90)
    (a,) = lot_alerts(t, AS_OF)
    assert a.legal_reference is None
    assert a.message == "AO 12 : J120 dans 1 jour (28/11/2026), fin de validité des offres."


@pytest.mark.parametrize("label,offset,expected,level", [
    (12, 1 - 121, "AO 12 : J120 dans 1 jour (28/11/2026 ; 120 jours légaux, art. X, v-test : 27/11/2026), "
                  "fin de validité des offres.", "reminder"),
    (13, -121, "AO 13 : J120 aujourd'hui (27/11/2026 ; 120 jours légaux, art. X, v-test : 26/11/2026), "
               "fin de validité des offres.", "due"),
    (11, -130, "AO 11, lot 2 : validité des offres expirée depuis 9 jours (J120 le 18/11/2026 ; "
               "120 jours légaux, art. X, v-test : 17/11/2026), contrat non signé — "
               "à remonter à la Direction générale.", "escalation"),
    (14, -122, "AO 14 : validité des offres expirée depuis 1 jour (J120 le 26/11/2026 ; "
               "120 jours légaux, art. X, v-test : 25/11/2026), contrat non signé.", "overdue"),
], ids=["before_due", "due_today", "expired_escalation", "expired_overdue"])
def test_gate_open_messages(monkeypatch, label, offset, expected, level):
    open_gate(monkeypatch)
    t = lot(label, "under_evaluation", lot_index=2 if label == 11 else None, opening=offset,
            sent_for_evaluation=-100)
    (a,) = lot_alerts(t, AS_OF)
    assert a.message == expected and a.level == level
    assert a.kind == "contractual"
    ref = a.legal_reference
    assert ref.kind == "legal" and ref.due == a.due - timedelta(days=1)
    assert ref.flags == ["stub_flag"] and ref.article == "X" and ref.version == "v-test"


def test_only_j120_alert_carries_legal_reference(monkeypatch):
    open_gate(monkeypatch)
    j60 = lot_alerts(lot(1, "opened", opening=-58), AS_OF)
    assert [a.milestone for a in j60] == ["j60"] and j60[0].legal_reference is None
    assert "légaux" not in j60[0].message
    t = lot(2, "at_commission", opening=-60, sent_for_evaluation=-55, evaluation_report=-30,
            commission_submission=-23)
    (a72,) = [a for a in lot_alerts(t, AS_OF) if a.milestone == "control_commission_opinion"]
    assert a72.legal_reference is None and "légaux" not in a72.message


def test_legal_date_raises_no_alert(monkeypatch):
    open_gate(monkeypatch)
    t = lot(1, "under_evaluation", opening=1 - 121, sent_for_evaluation=-90)  # legal today, J120 tomorrow
    assert levels(lot_alerts(t, AS_OF)) == [("j120", "reminder", 1)]


# ---- synthetic portfolio (JSON source) --------------------------------------
def test_synthetic_alerts_on_27_november():
    got = list_alerts_public(date(2026, 11, 27))
    # hand-derived from the portfolio table: J120 = opening + 121 days, days_left = J120 - 2026-11-27
    expected = {
        ("111.1", "j120", "escalation", -39), ("111.2", "j120", "escalation", -39),
        ("110", "j120", "escalation", -6),      # first value past the overdue band
        ("108", "j120", "overdue", -3),
        ("109", "j120", "overdue", -5),         # band edge
        ("114", "control_commission_opinion", "overdue", -1),
        ("105", "j90", "due", 0),               # checkpoint
        ("107", "j120", "due", 0),
        ("104.1", "j60", "reminder", 1), ("104.2", "j60", "reminder", 1),
        ("104.3", "j60", "reminder", 1),        # checkpoint
        ("106", "j120", "reminder", 5),         # band edge
    }
    assert len(got) == 12
    assert {(a.lot_id, a.milestone, a.level, a.days_left) for a in got} == expected
    assert got[0].level == "escalation"
    by_level = {}
    for a in got:
        by_level[a.level] = by_level.get(a.level, 0) + 1
    assert by_level == {"escalation": 3, "overdue": 3, "due": 2, "reminder": 4}
    due = sorted((a.lot_id, a.milestone) for a in got if a.level == "due")
    assert due == [("105", "j90"), ("107", "j120")]
    assert not [a for a in got if a.n in (101, 102, 103, 112, 113, 115, 116, 117, 118)]


def test_synthetic_tender_106_reminder_from_28_november():
    (a,) = list_alerts_public(date(2026, 11, 28), n=106)
    assert (a.milestone, a.level, a.days_left) == ("j120", "reminder", 4)
