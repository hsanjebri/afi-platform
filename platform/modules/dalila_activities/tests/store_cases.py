"""Behavioural cases every `ActivityStore` must pass. Each case takes a store factory (a callable returning a fresh,
empty store); the memory store runs them in `test_store_memory.py`, the SQL store runs the same functions unchanged.
All documents, zones and clauses are invented."""
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from modules.dalila_activities.contract import Actor, ActivityRow, DocumentRead, NewRow, ProposedRow

StoreFactory = Callable[[], object]

T0 = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
ZONE = 7
ALICE = Actor(id="alice", name="Alice Reviewer")
BOB = Actor(id="bob", name="Bob Reviewer")

_ROW_FIELDS = ("id", "version", "kind", "activity_id", "other_activity_id", "status", "condition", "document_id",
               "page", "quote")


def fingerprint(rows: list[ActivityRow], documents: list[DocumentRead]) -> str:
    """Same shape as the real zone fingerprint: kept rows, current document ids."""
    kept = [{f: getattr(r, f) for f in _ROW_FIELDS} for r in sorted(rows, key=lambda r: r.id)
            if r.state in ("pending", "confirmed")]
    payload = {"rows": kept, "documents": sorted(d.id for d in documents if d.current)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def proposed(activity_id="plastics", status="forbidden", page=1, quote="Les activites de plasturgie sont interdites.",
             **extra) -> ProposedRow:
    return ProposedRow(kind="activity", activity_id=activity_id, status=status, page=page, quote=quote, **extra)


def pages(count=2):
    return [(n, "text_layer", f"page {n} text") for n in range(1, count + 1)]


def extract(store, sha="a" * 64, zone=ZONE, zone_document_id=1, rows=None, at=T0, page_count=2):
    rows = [proposed(), proposed("textiles", "allowed", quote="Les activites textiles sont autorisees.")] \
        if rows is None else rows
    return store.save_extraction(zone, zone_document_id, "specs.pdf", sha, pages(page_count), rows, at)


def edit(store, row_id, **updates):
    row = store.get_row(row_id)
    return store.save_row(row.model_copy(update=updates), row.version)


def begin(store, actor=ALICE, zone=ZONE, nonce="n1", expected=None):
    expected = expected or fingerprint(store.list_rows(zone), store.list_documents(zone))
    return store.begin_confirmation(zone, expected, fingerprint, "vocab-fp", "to_confirm", actor, False, 0, 0, nonce)


def activate(store, confirmation):
    return store.activate_confirmation(confirmation.id, fingerprint)


def states(store, zone=ZONE):
    return [(r.id, r.state, r.version) for r in store.list_rows(zone)]


# ------------------------------------------------------------------ documents

def test_extraction_is_saved_with_pages_and_rows(make_store):
    store = make_store()
    assert store.ping() is True
    document = extract(store)
    assert document.current and document.page_count == 2
    assert document.read_at == document.last_read_at == T0
    assert store.get_document(document.id) == document
    assert store.current_document(1) == document
    assert store.document_by_sha(1, "a" * 64) == document
    assert store.document_by_sha(1, "b" * 64) is None
    assert store.list_documents(ZONE) == [document]
    assert store.list_documents(ZONE + 1) == []
    assert [(p.number, p.source, p.text) for p in store.pages(document.id)] == [
        (1, "text_layer", "page 1 text"), (2, "text_layer", "page 2 text")]
    assert store.get_page(document.id, 2).text == "page 2 text"
    assert store.get_page(document.id, 3) is None
    rows = store.list_rows(ZONE)
    assert [(r.activity_id, r.state, r.proposed_by, r.version, r.document_id) for r in rows] == [
        ("plastics", "pending", "pattern", 1, document.id), ("textiles", "pending", "pattern", 1, document.id)]
    assert store.get_row(rows[0].id) == rows[0]
    assert store.get_row(999) is None


def test_new_version_becomes_current(make_store):
    store = make_store()
    a = extract(store, sha="a" * 64)
    b = extract(store, sha="b" * 64, at=T0 + timedelta(hours=1), rows=[])
    docs = {d.id: d for d in store.list_documents(ZONE)}
    assert not docs[a.id].current and docs[b.id].current
    assert store.current_document(1).id == b.id
    assert store.get_document(a.id).current is False
    other = extract(store, sha="c" * 64, zone_document_id=2)  # another document of the zone keeps its own current
    assert store.current_document(1).id == b.id and store.current_document(2).id == other.id
    assert len(store.list_rows(ZONE)) == 4  # the old version's rows are kept


def test_restoring_an_old_version_makes_it_current(make_store):
    store = make_store()
    a = extract(store, sha="a" * 64)
    extract(store, sha="b" * 64, at=T0 + timedelta(hours=1), rows=[proposed("glass", quote="Le verre est interdit ici.")])
    pages_before = [len(store.pages(d.id)) for d in store.list_documents(ZONE)]
    rows_before = store.list_rows(ZONE)
    later = T0 + timedelta(hours=2)
    restored = store.make_current(a.id, later)
    assert restored.id == a.id and restored.current and restored.last_read_at == later and restored.read_at == T0
    current = [d for d in store.list_documents(ZONE) if d.current]
    assert [d.id for d in current] == [a.id]
    assert store.current_document(1).id == a.id
    assert [len(store.pages(d.id)) for d in store.list_documents(ZONE)] == pages_before
    assert store.list_rows(ZONE) == rows_before
    assert len(store.list_documents(ZONE)) == 2


def test_make_current_is_per_document(make_store):
    store = make_store()
    a = extract(store, sha="a" * 64)
    other = extract(store, sha="c" * 64, zone_document_id=2)
    store.make_current(a.id, T0 + timedelta(hours=1))
    assert store.current_document(2).id == other.id and store.current_document(1).id == a.id


# ------------------------------------------------------------------ rows

def test_save_row_refuses_a_stale_version(make_store):
    store = make_store()
    extract(store)
    row = store.list_rows(ZONE)[0]
    saved = store.save_row(row.model_copy(update={"status": "allowed"}), 1)
    assert saved.version == 2 and saved.status == "allowed" and saved.updated_at >= row.updated_at
    assert saved.created_at == row.created_at
    assert store.save_row(row.model_copy(update={"status": "forbidden"}), 1) is None
    assert store.get_row(row.id) == saved
    assert store.save_row(saved, 2).version == 3


def test_insert_row_is_pending_version_one(make_store):
    store = make_store()
    document = extract(store)
    row = store.insert_row(NewRow(kind="adjacency", zone_code=ZONE, activity_id="plastics",
                                  other_activity_id="textiles", status="forbidden", document_id=document.id,
                                  page=2, quote="Pas de voisinage entre ces activites."), "person")
    assert (row.state, row.version, row.proposed_by, row.zone_code) == ("pending", 1, "person", ZONE)
    assert store.get_row(row.id) == row


# ------------------------------------------------------------------ confirmations

def test_begin_refuses_a_moved_fingerprint(make_store):
    store = make_store()
    extract(store)
    seen = fingerprint(store.list_rows(ZONE), store.list_documents(ZONE))
    edit(store, store.list_rows(ZONE)[0].id, status="allowed")
    assert begin(store, expected=seen) is None
    assert store.get_confirmation(1) is None and store.active_confirmation(ZONE) is None


def test_begin_always_creates_a_new_attempt(make_store):
    store = make_store()
    extract(store)
    first = begin(store, ALICE, nonce="n-a")
    second = begin(store, BOB, nonce="n-b")
    assert first.id != second.id and first.nonce != second.nonce
    assert (first.confirmed_by_id, second.confirmed_by_id) == ("alice", "bob")
    assert (first.confirmed_by_name, second.confirmed_by_name) == ("Alice Reviewer", "Bob Reviewer")
    assert first.state == second.state == "pending_audit"
    assert first.fingerprint == second.fingerprint
    assert first.audit_key == f"dalila_activities:zone:{ZONE}:confirmation:{first.id}:n-a"
    assert second.audit_key == f"dalila_activities:zone:{ZONE}:confirmation:{second.id}:n-b"
    assert (first.row_count, first.vocabulary_fingerprint, first.vocabulary_status) == (2, "vocab-fp", "to_confirm")
    assert store.get_confirmation(first.id) == first and store.get_confirmation(second.id) == second
    again = begin(store, ALICE, nonce="n-c")  # the same reviewer again is a third attempt
    assert again.id not in (first.id, second.id)


def test_activate_pending_and_current_switches(make_store):
    store = make_store()
    extract(store)
    first = begin(store)
    result, active = activate(store, first)
    assert result == "activated" and active.state == "active" and active.id == first.id
    assert store.active_confirmation(ZONE) == active
    edit(store, store.list_rows(ZONE)[0].id, status="conditional", condition="Sous reserve d'un accord.")
    second = begin(store, BOB, nonce="n2")
    result, active = activate(store, second)
    assert result == "activated" and store.active_confirmation(ZONE).id == second.id
    assert store.get_confirmation(first.id).state == "superseded"


def test_activate_after_the_table_moved_abandons(make_store):
    store = make_store()
    extract(store)
    attempt = begin(store)
    edit(store, store.list_rows(ZONE)[0].id, status="allowed")
    rows_before = states(store)
    result, closed = activate(store, attempt)
    assert result == "abandoned" and closed.state == "abandoned"
    assert store.get_confirmation(attempt.id).state == "abandoned"
    assert store.active_confirmation(ZONE) is None
    assert states(store) == rows_before


def test_activate_after_a_document_switch_abandons(make_store):
    store = make_store()
    a = extract(store, sha="a" * 64)
    extract(store, sha="b" * 64, at=T0 + timedelta(hours=1), rows=[])
    attempt = begin(store)
    store.make_current(a.id, T0 + timedelta(hours=2))
    result, _ = activate(store, attempt)
    assert result == "abandoned" and store.active_confirmation(ZONE) is None


def test_activate_abandoned_does_nothing(make_store):
    store = make_store()
    extract(store)
    winner = begin(store)
    activate(store, winner)
    edit(store, store.list_rows(ZONE)[0].id, status="allowed")
    stale = begin(store, BOB, nonce="n2")
    edit(store, store.list_rows(ZONE)[1].id, status="forbidden")
    rows_before, snapshot_before = states(store), store.snapshot(winner.id)
    result, closed = activate(store, stale)
    assert result == "abandoned" and closed.state == "abandoned"
    assert store.active_confirmation(ZONE).id == winner.id
    assert store.get_confirmation(winner.id).state == "active"
    assert states(store) == rows_before and store.snapshot(winner.id) == snapshot_before


def test_activate_same_fingerprint_as_active_is_already_confirmed(make_store):
    store = make_store()
    extract(store)
    early = begin(store, ALICE, nonce="n-a")
    late = begin(store, BOB, nonce="n-b")
    assert activate(store, early)[0] == "activated"
    rows_before, snapshot_before = states(store), store.snapshot(early.id)
    result, closed = activate(store, late)
    assert result == "already_confirmed" and closed.state == "already_confirmed"
    assert closed.confirmed_by_id == "bob"
    assert store.get_confirmation(late.id).state == "already_confirmed"
    active = store.active_confirmation(ZONE)
    assert active.id == early.id and active.confirmed_by_id == "alice"
    assert states(store) == rows_before and store.snapshot(early.id) == snapshot_before


def test_activate_twice_is_not_pending(make_store):
    store = make_store()
    extract(store)
    attempt = begin(store)
    assert activate(store, attempt)[0] == "activated"
    result, unchanged = activate(store, attempt)
    assert result == "not_pending" and unchanged.state == "active"
    assert store.active_confirmation(ZONE).id == attempt.id


def test_activate_not_pending_states_change_nothing(make_store):
    store = make_store()
    extract(store)
    failed = begin(store, nonce="n1")
    store.fail_confirmation(failed.id)
    result, unchanged = activate(store, failed)
    assert result == "not_pending" and unchanged.state == "audit_failed"
    assert store.active_confirmation(ZONE) is None
    assert states(store) == [(1, "pending", 1), (2, "pending", 1)]


def test_fail_marks_only_a_pending_attempt(make_store):
    store = make_store()
    extract(store)
    pending = begin(store, ALICE, nonce="n-a")
    other = begin(store, BOB, nonce="n-b")
    active_attempt = begin(store, BOB, nonce="n-c")
    activate(store, active_attempt)
    store.fail_confirmation(pending.id)
    assert store.get_confirmation(pending.id).state == "audit_failed"
    assert store.get_confirmation(other.id).state == "pending_audit"
    store.fail_confirmation(active_attempt.id)
    assert store.get_confirmation(active_attempt.id).state == "active"
    result, _ = activate(store, other)
    assert result == "already_confirmed"
    store.fail_confirmation(other.id)
    assert store.get_confirmation(other.id).state == "already_confirmed"
    store.fail_confirmation(pending.id)
    assert store.get_confirmation(pending.id).state == "audit_failed"
    store.fail_confirmation(999)  # unknown: nothing happens


def test_snapshot_is_frozen_after_a_row_edit(make_store):
    store = make_store()
    extract(store)
    store.save_row(store.list_rows(ZONE)[1].model_copy(update={"state": "rejected"}), 1)  # a rejected row is not kept
    attempt = begin(store)
    snapshot = store.snapshot(attempt.id)
    assert [r.activity_id for r in snapshot] == ["plastics"] and attempt.row_count == 1
    assert [(r.id, r.version) for r in snapshot] == [(1, 1)]
    edit(store, 1, status="allowed", quote="Un autre texte tout a fait different.")
    store.insert_row(NewRow(kind="activity", zone_code=ZONE, activity_id="glass", status="forbidden",
                            document_id=1, page=1, quote="Le verre est interdit ici."), "person")
    assert store.snapshot(attempt.id) == snapshot
    assert snapshot[0].status == "forbidden" and snapshot[0].version == 1


def test_a_confirmed_row_edited_back_to_pending_leaves_the_snapshot_untouched(make_store):
    store = make_store()
    extract(store)
    attempt = begin(store)
    activate(store, attempt)
    assert store.get_row(1).state == "confirmed"
    saved = edit(store, 1, state="pending", status="allowed")
    assert (saved.state, saved.version, saved.status) == ("pending", 2, "allowed")
    assert store.active_confirmation(ZONE).id == attempt.id
    frozen = store.snapshot(attempt.id)
    assert [(r.id, r.state, r.status) for r in frozen if r.id == 1] == [(1, "confirmed", "forbidden")]


def test_one_active_confirmation_per_zone(make_store):
    store = make_store()
    extract(store)
    extract(store, sha="d" * 64, zone=ZONE + 1, zone_document_id=5, rows=[proposed(quote="Le bois est interdit ici.")])
    first = begin(store, nonce="n1")
    activate(store, first)
    other_zone = begin(store, zone=ZONE + 1, nonce="n2")
    activate(store, other_zone)
    edit(store, 1, status="allowed")
    second = begin(store, BOB, nonce="n3")
    activate(store, second)
    ids = [c.id for c in (store.get_confirmation(i) for i in range(1, 10)) if c is not None and c.state == "active"]
    assert sorted(ids) == sorted([second.id, other_zone.id])
    assert store.active_confirmation(ZONE).id == second.id
    assert store.active_confirmation(ZONE + 1).id == other_zone.id
    assert store.get_confirmation(first.id).state == "superseded"


def test_activation_marks_snapshot_rows_confirmed_without_new_versions(make_store):
    store = make_store()
    extract(store)
    store.save_row(store.list_rows(ZONE)[1].model_copy(update={"state": "rejected"}), 1)
    attempt = begin(store)
    assert states(store) == [(1, "pending", 1), (2, "rejected", 2)]
    updated_before = store.get_row(1).updated_at
    activate(store, attempt)
    assert states(store) == [(1, "confirmed", 1), (2, "rejected", 2)]
    assert store.get_row(1).updated_at == updated_before
    assert [(r.id, r.state, r.version) for r in store.snapshot(attempt.id)] == [(1, "confirmed", 1)]


ALL_CASES = [
    test_extraction_is_saved_with_pages_and_rows,
    test_new_version_becomes_current,
    test_restoring_an_old_version_makes_it_current,
    test_make_current_is_per_document,
    test_save_row_refuses_a_stale_version,
    test_insert_row_is_pending_version_one,
    test_begin_refuses_a_moved_fingerprint,
    test_begin_always_creates_a_new_attempt,
    test_activate_pending_and_current_switches,
    test_activate_after_the_table_moved_abandons,
    test_activate_after_a_document_switch_abandons,
    test_activate_abandoned_does_nothing,
    test_activate_same_fingerprint_as_active_is_already_confirmed,
    test_activate_twice_is_not_pending,
    test_activate_not_pending_states_change_nothing,
    test_fail_marks_only_a_pending_attempt,
    test_snapshot_is_frozen_after_a_row_edit,
    test_a_confirmed_row_edited_back_to_pending_leaves_the_snapshot_untouched,
    test_one_active_confirmation_per_zone,
    test_activation_marks_snapshot_rows_confirmed_without_new_versions,
]
