"""Validation of an internal rule: who may, what is refused, and the only way a rule becomes active."""
import pytest

from modules.proc_rules import internal
from modules.proc_rules.internal import InternalDecisionRefused
from modules.proc_rules.tests.helpers import real_catalogue
from modules.proc_rules.tests.internal_helpers import (
    DG_RULE, NOTE, PERSON, RULE, log, note_awaiting, note_received, state, validate,
)

ALL_ROLES = ["super_admin", "procurement_officer", "committee_secretariat", "evaluation_member", "technical",
             "finance", "director_general", "legal_admin", "investor", "", "root"]


def refused(**kw) -> str:
    with pytest.raises(InternalDecisionRefused) as exc:
        validate(**kw)
    return exc.value.reason


def test_an_internal_rule_is_inactive_until_validated():
    note_received()
    s = state()
    assert (s.status, s.kind, s.review_needed, s.decision) == ("inactive", "internal", False, None)
    assert s.note == NOTE and s.version is None and s.article is None  # cites the note, never a decree article


@pytest.mark.parametrize("role", ALL_ROLES)
def test_role_matrix(role):
    note_received()
    if role in ("legal_admin", "director_general"):
        assert validate(role=role).role == role
        assert state().status == "active"
    else:
        assert refused(role=role) == "role_not_allowed"
        assert log() == [] and state().status == "inactive"


def test_the_caller_can_narrow_the_roles_but_never_widen_them():
    note_received()
    assert refused(role="legal_admin", allowed_roles=frozenset({"director_general"})) == "role_not_allowed"
    assert refused(role="procurement_officer", allowed_roles=frozenset({"procurement_officer"})) == "role_not_allowed"
    assert validate(role="director_general", allowed_roles=frozenset({"director_general"})).role == "director_general"


@pytest.mark.parametrize("who", ["system", "Agent", "claude", "  ", "x", "robot", "LLM", "cron job", "", "12"])
def test_machine_identities_are_refused(who):
    note_received()
    assert refused(by=who) == "machine_identity"
    assert log() == []


def test_validation_is_refused_while_the_note_is_awaiting_or_unknown():
    assert refused() == "note_not_received"            # no note recorded at all
    note_awaiting()
    assert refused() == "note_not_received"            # recorded, not received
    assert log() == [] and state().status == "inactive"
    note_received()
    assert validate().action == "validate"


def test_fingerprint_must_be_the_one_reviewed():
    note_received()
    good = state().fingerprint
    assert refused(fingerprint="0" * 64) == "fingerprint_mismatch"
    assert refused(fingerprint=good[:-1] + ("0" if good[-1] != "0" else "1")) == "fingerprint_mismatch"
    cat = real_catalogue()
    reviewed = state(cat).fingerprint
    cat.rule(RULE)["days"] = 16                          # the values changed after the person read them
    assert refused(cat=cat, fingerprint=reviewed) == "fingerprint_mismatch"
    assert log() == []


def test_reason_unknown_rule_and_not_an_internal_rule():
    note_received()
    assert refused(reason="   ") == "reason_required"
    assert refused(rule_id="no_such_rule", fingerprint="0" * 64) == "unknown_rule"
    assert refused(rule_id="offer_validity_legal_120") == "not_an_internal_rule"
    assert refused(rule_id="late_penalty") == "not_an_internal_rule"


def test_the_decision_records_who_what_and_which_snapshot():
    note_received()
    fp = state().fingerprint
    d = validate(role="director_general", reason="  Relue avec la note fictive  ")
    assert (d.decision_id, d.rule_id, d.action, d.kind_pinned, d.fingerprint, d.decided_by, d.role, d.note_ref,
            d.reason, d.undoes) == (1, RULE, "validate", "internal", fp, PERSON, "director_general", NOTE,
                                    "Relue avec la note fictive", None)
    assert d.effective_at is not None
    assert state().decision == d and state().status == "active"


def test_each_internal_rule_is_validated_on_its_own():
    note_received()
    validate(rule_id=RULE)
    assert state(rule_id=RULE).status == "active" and state(rule_id=DG_RULE).status == "inactive"


def test_only_internal_py_writes_the_decision_log_and_each_writer_checks_the_person_first():
    import ast
    from pathlib import Path
    root = Path(internal.__file__).parent
    writers = set()
    for path in root.glob("*.py"):
        if "decisions_" in path.name:
            continue
        if "decisions.store().append(" in path.read_text(encoding="utf-8"):
            writers.add(path.name)
    assert writers == {"internal.py"}
    tree = ast.parse(Path(internal.__file__).read_text(encoding="utf-8"))
    for fn in ("validate_internal_rule", "deactivate_internal_rule", "undo_internal_decision"):
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn)
        calls = [c.func.id for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
        assert calls.index("_check_actor") < calls.index("_commit"), fn
