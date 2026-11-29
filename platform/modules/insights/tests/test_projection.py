from datetime import UTC, datetime

import pytest

from kernel.events import Event
from modules.insights import projection
from modules.insights.contract import CAPTURED_EVENTS, BreakdownRow
from modules.insights.projection import project, release_whole
from modules.proc_contracts import contract as proc_contracts

REF = "a" * 63 + "1"
FP = "0123abcd"
AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
MARKER = "MARKER free text with spaces"


def ev(name, payload, source=None, id="e1"):
    return Event(name=name, payload=payload, source=source or name.split(".")[0], at=AT, id=id)


def test_step_recorded_projection():
    out = project(ev("proc_contracts.step_recorded", {
        "id": 7, "lot_id": "11.2", "step": "opening", "on": "2026-11-18", "previous": None,
        "recorded_by": "u-1", "recorded_at": "2026-11-18T08:00:00Z", "correction": False,
        "note": "text", "status_before": "published", "status_after": "opened", "flags": ["a", "b"],
        "session_ref": REF, "session_key_fp": FP, "actor_kind": "user"}))
    assert out.model_dump() == {
        "event_id": "e1", "name": "proc_contracts.step_recorded", "module": "proc_contracts", "at": AT,
        "target_id": "11.2", "session_ref": REF, "session_key_fp": FP, "actor_kind": "user",
        "attrs": {"step": "opening", "on": "2026-11-18", "correction": False,
                  "status_before": "published", "status_after": "opened", "n_flags": 2}}


def test_alert_raised_projection():
    out = project(ev("proc_contracts.alert_raised", {
        "id": 42, "lot_id": "3", "n": 3, "milestone": "j120", "level": "due", "change": "raised",
        "due": "2026-12-01", "days_left": 4, "kind": "legal", "rule_status": "active",
        "rule_id": "offer_validity", "status": "new", "message": "x", "legal_reference": "y",
        "session_ref": None, "session_key_fp": None, "actor_kind": "system"}))
    assert out.target_id == "42" and out.session_ref is None and out.actor_kind == "system"
    assert out.attrs == {"lot_id": "3", "n": 3, "milestone": "j120", "level": "due", "change": "raised",
                         "due": "2026-12-01", "days_left": 4, "kind": "legal", "rule_status": "active",
                         "rule_id": "offer_validity", "status": "new"}


@pytest.mark.parametrize("name", ["proc_contracts.alert_acknowledged", "proc_contracts.alert_resolved"])
def test_alert_ack_and_resolved_projection(name):
    out = project(ev(name, {"alert_id": 9, "lot_id": "5", "milestone": "j90", "level": "overdue",
                            "session_ref": REF, "session_key_fp": FP, "actor_kind": "user", "by": "x"}))
    assert out.target_id == "9"
    assert out.attrs == {"lot_id": "5", "milestone": "j90", "level": "overdue"}
    assert out.actor_kind == "user"


def test_import_completed_projection():
    out = project(ev("proc_importers.import_completed", {
        "run_id": "run-2026.1", "as_of": "2026-11-27", "regenerated_from_raw": True, "tender_lots": 10,
        "plan_items": 4, "reapplied_steps": 2, "conflicts": 0, "orphan_events": 1,
        "session_ref": None, "session_key_fp": None, "actor_kind": "system"}))
    assert out.target_id == "run-2026.1" and out.module == "proc_importers"
    assert out.attrs == {"as_of": "2026-11-27", "regenerated_from_raw": True, "tender_lots": 10,
                         "plan_items": 4, "reapplied_steps": 2, "conflicts": 0, "orphan_events": 1}


def test_free_text_fields_are_dropped():
    out = project(ev("proc_contracts.step_recorded", {
        "id": 1, "lot_id": "1", "step": f"... {MARKER} ...", "on": "2026-11-18", "previous": None,
        "note": MARKER, "recorded_by": MARKER, "message": MARKER, "source": MARKER,
        "legal_reference": MARKER, "audience": MARKER, "flags": [MARKER], "recorded_at": MARKER,
        "unknown_key": MARKER, "status_before": MARKER, "status_after": "opened", "correction": False}))
    assert out is not None and "MARKER" not in out.model_dump_json()
    assert out.attrs["n_flags"] == 1 and "step" not in out.attrs


def test_marker_in_target_is_dropped():
    out = project(ev("proc_contracts.step_recorded", {"lot_id": MARKER}))
    assert out.target_id is None and "MARKER" not in out.model_dump_json()


def test_session_ref_kept_as_received():
    out = project(ev("proc_contracts.alert_acknowledged",
                     {"session_ref": REF, "session_key_fp": FP, "actor_kind": "agent"}))
    assert (out.session_ref, out.session_key_fp, out.actor_kind) == (REF, FP, "agent")


@pytest.mark.parametrize("ref,fp", [
    (REF, None), (REF, "0123abc"), (REF, "0123abcg"), (REF, "0123ABCD"),
    ("a" * 63, FP), ("A" * 64, FP), ("g" * 64, FP), (None, FP), (123, FP),
])
def test_ref_without_fingerprint_is_dropped(ref, fp):
    out = project(ev("proc_contracts.alert_acknowledged", {"session_ref": ref, "session_key_fp": fp}))
    assert out.session_ref is None and out.session_key_fp is None and out.actor_kind == "system"


def test_valid_session_without_actor_kind_is_a_user():
    out = project(ev("proc_contracts.alert_acknowledged", {"session_ref": REF, "session_key_fp": FP}))
    assert out.actor_kind == "user"


def test_unknown_event_or_wrong_source_is_rejected():
    assert project(ev("proc_contracts.something_else", {})) is None
    assert project(ev("proc_contracts.alert_raised", {}, source="proc_importers")) is None
    assert project(ev("proc_contracts.alert_raised", {}, source="proc_contracts")) is not None


def test_wrong_kinds_are_dropped():
    out = project(ev("proc_importers.import_completed", {
        "run_id": "has space", "as_of": "2026-11-2", "regenerated_from_raw": 1, "tender_lots": True,
        "plan_items": 10**9 + 1, "reapplied_steps": 10**9, "conflicts": "3", "orphan_events": -(10**9)}))
    assert out.target_id is None
    assert out.attrs == {"reapplied_steps": 10**9, "orphan_events": -(10**9)}
    bad_date = project(ev("proc_importers.import_completed", {"as_of": "2026-13-01"}))
    assert "as_of" not in bad_date.attrs
    assert project(ev("proc_importers.import_completed", {"as_of": "20261127"})).attrs == {}


def test_every_captured_event_has_allowlist_and_dimensions():
    assert set(CAPTURED_EVENTS) == set(projection.ALLOWLIST) == set(projection.DIMENSIONS)
    for name, dims in projection.DIMENSIONS.items():
        attrs = projection.ALLOWLIST[name][2]
        assert set(dims) <= set(attrs)


def test_every_synthetic_lot_id_is_a_valid_id():
    lots = proc_contracts.list_tenders()
    assert lots
    for lot in lots:
        assert projection.ID_RE.fullmatch(lot.id), lot.id


def _row(n_sessions, dimension="all", value=""):
    return BreakdownRow(day="2026-11-20", event_name="proc_contracts.step_recorded", dimension=dimension,
                        value=value, n_events=10, n_sessions=n_sessions)


def test_release_whole_threshold():
    rows = [_row(4), _row(5, "step", "opening"), _row(0, "step", "x"), _row(9, "step", "y")]
    # the step group holds a cell of 0 sessions: withheld whole; the total (4) is under its own threshold
    assert release_whole(rows) == []
    assert [r.n_sessions for r in release_whole([_row(4), _row(5, "step", "opening"), _row(9, "step", "y")])] == [5, 9]


def test_total_released_while_subgroup_of_four_is_withheld():
    total, sub = _row(5), _row(4, "step", "opening")
    assert release_whole([total, sub]) == [total]
