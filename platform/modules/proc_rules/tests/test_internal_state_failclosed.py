"""An internal rule never switches on by itself: YAML, relabel, edit, newer note, amendment, errors all fail closed."""
from datetime import date

from modules.proc_legal import contract as legal
from modules.proc_rules import decisions
from modules.proc_rules.tests.helpers import real_catalogue
from modules.proc_rules.tests.internal_helpers import (
    DG_RULE, NOTE, NOTE_TEXT, RULE, invented_text, log, note_received, state, validate,
)


def test_yaml_active_is_ignored_and_flagged():
    note_received()
    cat = real_catalogue()
    cat.rule(RULE)["status"] = "active"
    s = state(cat)
    assert s.status == "inactive" and "yaml_status_ignored" in s.flags and s.review_needed is False
    assert log() == []


def test_yaml_status_edited_after_validation_needs_a_new_review():
    note_received()
    validate()
    cat = real_catalogue()
    cat.rule(RULE)["status"] = "active"
    s = state(cat)
    assert (s.status, s.review_needed) == ("inactive", True) and {"review_needed", "snapshot_changed"} <= set(s.flags)


def test_relabel_never_activates_before_or_after_validation():
    note_received()
    cat = real_catalogue()
    cat.rule(RULE).update(kind="contractual", status="active")
    before = state(cat)
    assert (before.status, before.review_needed, before.kind) == ("inactive", True, "contractual")
    assert "kind_changed" in before.flags
    validate()                                           # validated while still internal
    assert state().status == "active"
    after = state(cat)
    assert (after.status, after.review_needed) == ("inactive", True) and "kind_changed" in after.flags


def test_relabel_to_legal_with_a_citation_is_still_gated():
    note_received()
    cat = real_catalogue()
    cat.rule(RULE).update(kind="legal", citation={"text": "decree", "article": "1"}, status="active")
    s = state(cat)
    assert s.status == "inactive" and s.review_needed and "kind_changed" in s.flags


def test_a_relabelled_rule_stays_gated_through_the_decision_log():
    note_received()
    cat = real_catalogue()
    cat.rule("late_penalty")                              # an ordinary, ungated rule today
    assert not decisions.is_gated("late_penalty", cat.rule("late_penalty"))
    decisions.store().append(decisions.RuleDecision(
        rule_id="late_penalty", action="validate", kind_pinned="internal", fingerprint="a" * 64, decided_by="Amel Ben Salah",
        role="legal_admin", reason="Essai fictif (invente)"))
    assert decisions.is_gated("late_penalty", cat.rule("late_penalty"))
    assert state(cat, "late_penalty").status == "inactive"


def test_catalogue_edit_makes_review_needed_and_reverting_restores_the_reviewed_snapshot():
    note_received()
    validate()
    cat = real_catalogue()
    cat.rule(RULE)["days"] = 16
    s = state(cat)
    assert (s.status, s.review_needed) == ("inactive", True) and "snapshot_changed" in s.flags
    assert state(real_catalogue()).status == "active"    # the reviewed values are current again
    assert len(log()) == 1                               # nothing was written by the edit


def test_a_newer_note_never_activates_and_needs_a_new_validation():
    note_received()
    validate()
    note_received(text=NOTE_TEXT + " Revision fictive.")  # a newer receipt with another hash
    s = state()
    assert (s.status, s.review_needed) == ("inactive", True) and "snapshot_changed" in s.flags
    validate()
    assert state().status == "active" and len(log()) == 2


def test_a_newer_receipt_date_with_the_same_text_also_needs_review():
    note_received(on=date(2020, 1, 1))
    validate()
    note_received(on=date(2020, 2, 1))
    assert state().review_needed


def test_an_amendment_on_the_related_text_needs_review():
    text_id = invented_text()
    cat = real_catalogue()
    cat.rule(RULE)["related_text"] = text_id
    note_received()
    validate(cat)
    assert state(cat).status == "active"
    legal.add_amendment_link(text_id, "v1", "v2", "amends", "legal.admin")
    s = state(cat)
    assert (s.status, s.review_needed) == ("inactive", True) and "snapshot_changed" in s.flags


def test_unreadable_log_or_note_fails_closed(monkeypatch):
    note_received()
    validate()
    real_store = decisions.store

    def broken():
        raise RuntimeError("down")
    monkeypatch.setattr(decisions, "store", broken)
    s = state()
    assert (s.status, s.review_needed) == ("inactive", True) and "snapshot_unreadable" in s.flags
    monkeypatch.setattr(decisions, "store", real_store)
    monkeypatch.setattr(legal, "get_internal_note", lambda n: (_ for _ in ()).throw(RuntimeError("down")))
    s = state()
    assert (s.status, s.review_needed) == ("inactive", True) and "snapshot_unreadable" in s.flags


def test_deactivated_rule_reads_inactive_without_review_flag():
    note_received()
    validate()
    from modules.proc_rules.tests.internal_helpers import deactivate
    deactivate()
    s = state()
    assert (s.status, s.review_needed, s.flags) == ("inactive", False, [])


def test_the_dg_rule_cites_the_same_note_and_is_gated_alike():
    note_received()
    s = state(rule_id=DG_RULE)
    assert (s.status, s.kind, s.note) == ("inactive", "internal", NOTE)
