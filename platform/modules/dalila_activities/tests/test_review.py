"""Review and confirmation (the trust gate) on the memory store and the memory audit store. Everything is invented."""
import itertools
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from modules.audit import contract as audit
from modules.dalila_activities import review
from modules.dalila_activities.contract import (
    ACTION_CONFIRMATION_ABANDONED, ACTION_ZONE_CONFIRMED, DRAFT_LABEL, Actor, NewRow, ProposedRow, ReviewRefused,
    RowChanges, RowNotFound, ZoneDocumentRef, ZoneNotFound,
)
from modules.dalila_activities.settings import get_settings
from modules.dalila_activities.store import MemoryStore
from modules.dalila_activities.vocabulary import load_vocabulary

ALICE = Actor(id="alice", name="Alice Reviewer")
BOB = Actor(id="bob", name="Bob Reviewer")
T0 = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
PAGE_1 = "Les industries chimiques sont interdites dans la zone.\nLe textile est autorise sous reserve d'un avis."
PAGE_2 = "Les activites de logistique\nsont autorisees sur  la   parcelle nord."
Q_CHEM = "Les industries chimiques sont interdites dans la zone."
Q_TEXTILE = "Le textile est autorise sous reserve d'un avis."
Q_LOGISTICS = "Les activites de logistique sont autorisees sur la parcelle nord."
_zones = itertools.count(9100)


class FakeDirectory:
    def __init__(self, zone, listed):
        self.zone = zone
        self.listed = listed

    def zone_exists(self, zone_code):
        return zone_code == self.zone

    def zone_documents(self, zone_code):
        return [r for r in self.listed if r.zone_code == zone_code]

    def all_documents(self):
        return list(self.listed)

    def lot_zone(self, lot_id):
        return None


def _proposed(activity_id, status, quote, page=1, **extra):
    return ProposedRow(kind="activity", activity_id=activity_id, status=status, page=page, quote=quote, **extra)


@pytest.fixture
def env():
    zone = next(_zones)
    store = MemoryStore()
    vocab = load_vocabulary(get_settings().config_path())
    doc = store.save_extraction(
        zone, 1, "cahier.pdf", "a" * 64,
        [(1, "text_layer", PAGE_1), (2, "text_layer", PAGE_2)],
        [_proposed("chemical", "forbidden", Q_CHEM)], T0)
    directory = FakeDirectory(zone, [ZoneDocumentRef(id=1, zone_code=zone, doc_type="Cahier_Charges", file_name="c.pdf")])
    return SimpleNamespace(zone=zone, store=store, vocab=vocab, doc=doc, directory=directory)


def _table(e):
    return review.get_zone_table(e.store, e.directory, e.vocab, e.zone)


def _new(e, quote=Q_TEXTILE, page=1, activity_id="textile_clothing", status="conditional", document_id=None, **extra):
    fields = {"condition": "sous reserve d'un avis"} if status == "conditional" else {}
    return NewRow(kind="activity", zone_code=e.zone, activity_id=activity_id, status=status, quote=quote, page=page,
                  document_id=e.doc.id if document_id is None else document_id, **fields, **extra)


def _add(e, **kwargs):
    return review.add_row(e.store, e.vocab, _new(e, **kwargs), ALICE)


def _confirm(e, actor=ALICE, fingerprint=None, accept_incomplete=False):
    fingerprint = fingerprint or _table(e).pending_fingerprint
    return review.confirm_zone(e.store, e.directory, e.vocab, e.zone, fingerprint, actor,
                               accept_incomplete=accept_incomplete)


def _reason(excinfo):
    return excinfo.value.reason


def _confirmed_entries(e):
    return [x for x in audit.list_events(f"zone:{e.zone}", module="dalila_activities") if x.action == ACTION_ZONE_CONFIRMED]


def _actions(e):
    return [x.action for x in audit.list_events(f"zone:{e.zone}", module="dalila_activities")]


def _vocab_without(vocab, entry_id, fingerprint="changed"):
    return vocab.model_copy(update={"entries": [x for x in vocab.entries if x.id != entry_id],
                                    "fingerprint": fingerprint})


# ---------------------------------------------------------------- reading

def test_extracted_rows_are_labelled_a_valider(env):
    table = _table(env)
    assert table.label == DRAFT_LABEL == "à valider"
    assert [(r.state, r.label, r.proposed_by) for r in table.rows] == [("pending", DRAFT_LABEL, "pattern")]
    assert table.unread_documents == 0 and table.unread_pages == 0 and table.confirmation is None
    assert table.confirmation_current is False
    assert table.page_counts == {env.doc.id: {"text_layer": 2}}


def test_unknown_zone_is_not_found(env):
    with pytest.raises(ZoneNotFound):
        review.get_zone_table(env.store, env.directory, env.vocab, env.zone + 1)


def test_table_counts_a_listed_specification_without_a_read_version(env):
    other = ZoneDocumentRef(id=2, zone_code=env.zone, doc_type=" cahier_charges ", file_name="d.pdf")
    plan = ZoneDocumentRef(id=3, zone_code=env.zone, doc_type="plan", file_name="p.pdf")
    env.directory.listed += [other, plan]
    assert _table(env).unread_documents == 1


# ---------------------------------------------------------------- add (R2)

def test_add_stores_a_person_row_and_audits_it_without_validation(env):
    row = _add(env)
    assert (row.proposed_by, row.state, row.version) == ("person", "pending", 1)
    entry = [x for x in audit.list_events(f"activity_row:{row.id}", module="dalila_activities")][0]
    assert entry.action == "dalila_activities.row.added" and entry.actor == "alice" and entry.validation is None
    assert Q_TEXTILE not in str(entry.details) and "sous reserve" not in str(entry.details)


def test_add_refuses_a_quote_not_on_the_page(env):
    with pytest.raises(ReviewRefused) as e:
        _add(env, quote="Cette phrase ne figure pas sur la page un.")
    assert _reason(e) == "quote_not_on_page"
    assert len(env.store.list_rows(env.zone)) == 1


def test_add_refuses_a_case_folded_quote(env):
    with pytest.raises(ReviewRefused) as e:
        _add(env, quote=Q_TEXTILE.upper())
    assert _reason(e) == "quote_not_on_page"
    with pytest.raises(ReviewRefused):
        _add(env, quote="Le textile est autorisé sous réserve d'un avis.")  # accents added
    with pytest.raises(ReviewRefused):
        _add(env, quote="Le textile est autorise sous reserve d’un avis.")  # apostrophe form changed


def test_add_accepts_a_quote_with_different_line_breaks(env):
    row = _add(env, quote="Les activites de logistique\n  sont autorisees sur la parcelle  nord.", page=2,
               activity_id="logistics_storage", status="allowed")
    assert row.page == 2
    assert review.quote_on_page(Q_LOGISTICS, PAGE_2)


def test_add_refuses_an_unread_page(env):
    doc = env.store.save_extraction(env.zone, 5, "scan.pdf", "b" * 64, [(1, "unread", "")], [], T0)
    with pytest.raises(ReviewRefused) as e:
        _add(env, document_id=doc.id, quote="Le textile est autorise sous reserve d'un avis.")
    assert _reason(e) == "page_unread"


@pytest.mark.parametrize("page", [0, 3, -1])
def test_add_refuses_page_zero_and_past_the_end(env, page):
    # NewRow accepts any int page, so the refusal comes from review
    with pytest.raises(ReviewRefused) as e:
        _add(env, page=page)
    assert _reason(e) == "page_out_of_range"


def test_add_refuses_a_non_current_document(env):
    env.store.save_extraction(env.zone, 1, "cahier.pdf", "c" * 64, [(1, "text_layer", PAGE_1)], [], T0)
    with pytest.raises(ReviewRefused) as e:
        _add(env)  # still cites the first, now non-current, version
    assert _reason(e) == "document_not_current"


def test_add_refuses_a_document_of_another_zone_or_unknown(env):
    other = env.store.save_extraction(env.zone + 500, 9, "x.pdf", "d" * 64, [(1, "text_layer", PAGE_1)], [], T0)
    with pytest.raises(ReviewRefused) as e:
        _add(env, document_id=other.id)
    assert _reason(e) == "document_not_in_zone"
    with pytest.raises(ReviewRefused) as e:
        _add(env, document_id=9999)
    assert _reason(e) == "document_not_in_zone"


def test_add_refuses_an_activity_not_in_the_vocabulary(env):
    with pytest.raises(ReviewRefused) as e:
        _add(env, activity_id="space_mining")
    assert _reason(e) == "unknown_activity"
    with pytest.raises(ReviewRefused) as e:
        review.add_row(env.store, env.vocab, NewRow(
            kind="adjacency", zone_code=env.zone, activity_id="chemical", other_activity_id="nothing_here",
            status="forbidden", document_id=env.doc.id, page=1, quote=Q_CHEM), ALICE)
    assert _reason(e) == "unknown_activity"


# ---------------------------------------------------------------- edit and reject

def test_edit_reverifies_the_quote(env):
    row = env.store.list_rows(env.zone)[0]
    with pytest.raises(ReviewRefused) as e:
        review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(quote="Une phrase inventee, absente."),
                        ALICE)
    assert _reason(e) == "quote_not_on_page"
    with pytest.raises(ReviewRefused) as e:  # a page change re-checks the unchanged quote against the new page
        review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(page=2), ALICE)
    assert _reason(e) == "quote_not_on_page"
    assert env.store.get_row(row.id).version == row.version
    saved = review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(quote="industries chimiques sont"),
                            ALICE)
    assert saved.quote == "industries chimiques sont" and saved.version == row.version + 1


def test_edit_revalidates_the_merged_row_through_the_contract_rules(env):
    row = env.store.list_rows(env.zone)[0]
    with pytest.raises(ValueError):  # conditional without a condition
        review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="conditional"), ALICE)
    saved = review.edit_row(env.store, env.vocab, row.id, row.version,
                            RowChanges(status="conditional", condition="selon l'avis du comite"), ALICE)
    assert saved.condition == "selon l'avis du comite"
    with pytest.raises(ValueError):  # a condition on a non-conditional row
        review.edit_row(env.store, env.vocab, row.id, saved.version, RowChanges(status="allowed"), ALICE)
    cleared = review.edit_row(env.store, env.vocab, row.id, saved.version,
                              RowChanges(status="allowed", condition=None), ALICE)
    assert (cleared.status, cleared.condition) == ("allowed", None)


def test_edit_refuses_an_unknown_activity(env):
    row = env.store.list_rows(env.zone)[0]
    with pytest.raises(ReviewRefused) as e:
        review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(activity_id="space_mining"), ALICE)
    assert _reason(e) == "unknown_activity"


def test_edit_with_a_stale_version_is_refused(env):
    row = env.store.list_rows(env.zone)[0]
    review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="allowed"), ALICE)
    with pytest.raises(ReviewRefused) as e:
        review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="forbidden"), BOB)
    assert _reason(e) == "row_changed"
    with pytest.raises(ReviewRefused) as e:
        review.reject_row(env.store, row.id, row.version, BOB)
    assert _reason(e) == "row_changed"


def test_a_write_losing_the_race_at_the_store_is_refused(env, monkeypatch):
    row = env.store.list_rows(env.zone)[0]
    monkeypatch.setattr(env.store, "save_row", lambda saved, expected: None)
    for call in (lambda: review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="allowed"), ALICE),
                 lambda: review.reject_row(env.store, row.id, row.version, ALICE)):
        with pytest.raises(ReviewRefused) as e:
            call()
        assert _reason(e) == "row_changed"


def test_unknown_row_is_not_found(env):
    with pytest.raises(RowNotFound):
        review.reject_row(env.store, 4242, 1, ALICE)


def test_rejected_row_cannot_change(env):
    row = env.store.list_rows(env.zone)[0]
    rejected = review.reject_row(env.store, row.id, row.version, ALICE)
    assert rejected.state == "rejected" and rejected.version == row.version + 1
    for call in (lambda: review.edit_row(env.store, env.vocab, row.id, rejected.version, RowChanges(status="allowed"), ALICE),
                 lambda: review.reject_row(env.store, row.id, rejected.version, ALICE)):
        with pytest.raises(ReviewRefused) as e:
            call()
        assert _reason(e) == "row_decided"
    entry = audit.list_events(f"activity_row:{row.id}", module="dalila_activities")
    assert {x.action for x in entry} == {"dalila_activities.row.rejected"} and entry[0].validation is None


def test_edit_of_a_confirmed_row_returns_it_to_pending(env):
    _confirm(env)
    row = env.store.list_rows(env.zone)[0]
    assert row.state == "confirmed"
    edited = review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="allowed"), ALICE)
    assert edited.state == "pending"
    assert env.store.snapshot(env.store.active_confirmation(env.zone).id)[0].status == "forbidden"


# ---------------------------------------------------------------- fingerprint (R3)

def test_fingerprint_changes_when_a_document_becomes_current(env):
    before = _table(env).pending_fingerprint
    newer = env.store.save_extraction(env.zone, 1, "cahier.pdf", "e" * 64, [(1, "text_layer", PAGE_1)], [], T0)
    after_new = _table(env).pending_fingerprint
    assert after_new != before
    env.store.make_current(env.doc.id, T0)
    assert _table(env).pending_fingerprint == before  # the same set of current ids and rows again
    assert newer.id != env.doc.id


def test_fingerprint_covers_rows_and_the_vocabulary(env):
    rows, docs = env.store.list_rows(env.zone), env.store.list_documents(env.zone)
    base = review.table_fingerprint(rows, docs, "v1")
    assert review.table_fingerprint(rows, docs, "v2") != base
    assert review.table_fingerprint([rows[0].model_copy(update={"quote": rows[0].quote + " x"})], docs, "v1") != base
    assert review.table_fingerprint([rows[0].model_copy(update={"state": "rejected"})], docs, "v1") != base
    assert review.table_fingerprint([rows[0].model_copy(update={"state": "confirmed"})], docs, "v1") == base
    assert review.current_fingerprint_for(env.vocab)(rows, docs) == _table(env).pending_fingerprint


def test_confirm_refuses_a_changed_table(env):
    seen = _table(env).pending_fingerprint
    _add(env)
    with pytest.raises(ReviewRefused) as e:
        _confirm(env, fingerprint=seen)
    assert _reason(e) == "table_changed"
    assert env.store.active_confirmation(env.zone) is None and _confirmed_entries(env) == []


def test_confirm_refuses_a_changed_vocabulary(env):
    seen = _table(env).pending_fingerprint
    other = env.vocab.model_copy(update={"fingerprint": "different"})
    with pytest.raises(ReviewRefused) as e:
        review.confirm_zone(env.store, env.directory, other, env.zone, seen, ALICE)
    assert _reason(e) == "table_changed"


# ---------------------------------------------------------------- confirmation refusals

def test_confirm_refuses_conflicting_statuses(env):
    _add(env, activity_id="chemical", status="allowed", quote=Q_CHEM)
    with pytest.raises(ReviewRefused) as e:
        _confirm(env)
    assert _reason(e) == "conflicting_rows:chemical"


def test_confirm_refuses_rows_on_a_non_current_document(env):
    env.store.save_extraction(env.zone, 1, "cahier.pdf", "f" * 64, [(1, "text_layer", PAGE_1)], [], T0)
    with pytest.raises(ReviewRefused) as e:
        _confirm(env)
    assert _reason(e) == "superseded_rows:1"


def test_confirm_refuses_incomplete_unless_accepted(env):
    assert _confirm(env).accepted_incomplete is False  # 0 unread passes
    env.store.save_extraction(env.zone, 6, "scan.pdf", "1" * 64, [(1, "unread", ""), (2, "text_layer", PAGE_2)], [], T0)
    with pytest.raises(ReviewRefused) as e:
        _confirm(env)
    assert _reason(e) == "incomplete:1:0"
    done = _confirm(env, accept_incomplete=True)
    assert (done.accepted_incomplete, done.unread_pages, done.unread_documents) == (True, 1, 0)
    (entry,) = [x for x in _confirmed_entries(env) if x.dedupe_key == done.audit_key]
    assert entry.details["unread_pages"] == 1 and entry.details["accepted_incomplete"] is True


def test_confirm_refuses_without_a_read_document(env):
    empty = SimpleNamespace(zone=env.zone + 1, store=MemoryStore(), vocab=env.vocab,
                            directory=FakeDirectory(env.zone + 1, []))
    with pytest.raises(ReviewRefused) as e:
        _confirm(empty, fingerprint="whatever")
    assert _reason(e) == "no_document_read"


def test_confirm_for_an_unknown_zone_is_not_found(env):
    with pytest.raises(ZoneNotFound):
        review.confirm_zone(env.store, env.directory, env.vocab, env.zone + 1, "x", ALICE)


def test_confirm_with_no_kept_row_is_allowed(env):
    row = env.store.list_rows(env.zone)[0]
    review.reject_row(env.store, row.id, row.version, ALICE)
    done = _confirm(env)
    assert done.state == "active" and done.row_count == 0


def test_confirm_refuses_a_row_whose_vocabulary_id_was_removed(env):
    reloaded = _vocab_without(env.vocab, "chemical")
    seen = review.table_fingerprint(env.store.list_rows(env.zone), env.store.list_documents(env.zone),
                                    reloaded.fingerprint)
    with pytest.raises(ReviewRefused) as e:
        review.confirm_zone(env.store, env.directory, reloaded, env.zone, seen, ALICE)
    assert _reason(e) == "unknown_activity:chemical"
    assert env.store.active_confirmation(env.zone) is None


def test_confirm_refuses_an_unread_document_unless_accepted(env):
    env.directory.listed.append(ZoneDocumentRef(id=2, zone_code=env.zone, doc_type="cahier_charges", file_name="d.pdf"))
    with pytest.raises(ReviewRefused) as e:
        _confirm(env)
    assert _reason(e) == "incomplete:0:1"
    done = _confirm(env, accept_incomplete=True)
    assert done.unread_documents == 1 and done.accepted_incomplete is True
    assert _confirmed_entries(env)[0].details["unread_documents"] == 1


# ---------------------------------------------------------------- audit (R14, R4, R17)

def test_confirmation_is_audited_with_validation_and_no_text(env):
    _add(env)
    done = _confirm(env, actor=BOB)
    entries = _confirmed_entries(env)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.action == "dalila_activities.zone_table.confirmed" == ACTION_ZONE_CONFIRMED
    assert entry.dedupe_key == done.audit_key
    assert entry.actor == "bob" and entry.validation.by == "bob" and entry.validation.decision == "confirmed"
    assert entry.human_confirmed
    assert entry.target == f"zone:{env.zone}" and [s.ref for s in entry.sources] == ["zone_document:1"]
    assert set(entry.details) == {"zone_code", "confirmation_id", "fingerprint", "vocabulary_fingerprint",
                                  "vocabulary_status", "row_count", "accepted_incomplete", "unread_pages",
                                  "unread_documents"}
    text = str(entry.model_dump())
    for forbidden in ("industries", "textile", "reserve", "Alice", "Bob", "Reviewer"):
        assert forbidden not in text
    assert done.state == "active" and done.row_count == 2


def test_audit_rejects_the_action_without_validation(env):
    with pytest.raises(audit.AuditRejected):
        audit.record(audit.AuditEvent(
            dedupe_key=f"dalila_activities:test:{env.zone}", at=T0, actor="alice", actor_kind="user",
            module="dalila_activities", action=ACTION_ZONE_CONFIRMED, target=f"zone:{env.zone}"))


def test_audit_failure_leaves_the_zone_unconfirmed(env, monkeypatch):
    def fail(event):
        raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OSError")
    monkeypatch.setattr("modules.audit.contract.record", fail)
    with pytest.raises(audit.AuditWriteFailed):
        _confirm(env)
    assert env.store.get_confirmation(1).state == "audit_failed"
    assert env.store.active_confirmation(env.zone) is None
    assert [r.state for r in env.store.list_rows(env.zone)] == ["pending"]


def test_retry_after_audit_failure_is_a_new_attempt(env, monkeypatch):
    real = audit.record
    calls = []

    def flaky(event):
        calls.append(event)
        if len(calls) == 1:
            raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OSError")
        return real(event)
    monkeypatch.setattr("modules.audit.contract.record", flaky)
    with pytest.raises(audit.AuditWriteFailed):
        _confirm(env)
    done = _confirm(env)
    first, second = env.store.get_confirmation(1), env.store.get_confirmation(2)
    assert (first.state, second.state, done.id) == ("audit_failed", "active", 2)
    assert first.nonce != second.nonce and first.audit_key != second.audit_key
    assert [x.dedupe_key for x in _confirmed_entries(env)] == [second.audit_key]


def test_b_confirms_after_a_audit_failure(env, monkeypatch):
    real = audit.record
    calls = []

    def flaky(event):
        calls.append(event)
        if len(calls) == 1:
            raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OSError")
        return real(event)
    monkeypatch.setattr("modules.audit.contract.record", flaky)
    seen = _table(env).pending_fingerprint
    with pytest.raises(audit.AuditWriteFailed):
        _confirm(env, actor=ALICE, fingerprint=seen)
    done = _confirm(env, actor=BOB, fingerprint=seen)
    a, b = env.store.get_confirmation(1), env.store.get_confirmation(2)
    assert (a.state, a.confirmed_by_id) == ("audit_failed", "alice")
    assert (b.state, b.confirmed_by_id, done.id) == ("active", "bob", 2)
    (entry,) = _confirmed_entries(env)
    assert (entry.actor, entry.validation.by, entry.dedupe_key) == ("bob", "bob", b.audit_key)


def test_concurrent_same_fingerprint_one_active(env, monkeypatch):
    real = audit.record
    barrier = threading.Barrier(2, timeout=10)

    def meeting(event):
        barrier.wait()  # both attempts are past `begin` before either is recorded, hence before either activates
        return real(event)
    monkeypatch.setattr("modules.audit.contract.record", meeting)
    seen = _table(env).pending_fingerprint
    outcome = {}

    def run(actor):
        try:
            outcome[actor.id] = _confirm(env, actor=actor, fingerprint=seen)
        except ReviewRefused as refused:
            outcome[actor.id] = refused

    threads = [threading.Thread(target=run, args=(actor,)) for actor in (ALICE, BOB)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(15)
    assert not any(t.is_alive() for t in threads)
    winners = [v for v in outcome.values() if not isinstance(v, ReviewRefused)]
    losers = [v for v in outcome.values() if isinstance(v, ReviewRefused)]
    assert len(winners) == 1 and [x.reason for x in losers] == ["already_confirmed"]
    attempts = [env.store.get_confirmation(1), env.store.get_confirmation(2)]
    assert sorted(a.state for a in attempts) == ["active", "already_confirmed"]
    assert env.store.active_confirmation(env.zone).id == winners[0].id
    entries = {x.dedupe_key: x for x in _confirmed_entries(env)}
    assert set(entries) == {a.audit_key for a in attempts}
    for a in attempts:
        assert entries[a.audit_key].actor == a.confirmed_by_id == entries[a.audit_key].validation.by
    assert {a.confirmed_by_id for a in attempts} == {"alice", "bob"}
    assert ACTION_CONFIRMATION_ABANDONED not in _actions(env)


def test_interleaved_confirmations_keep_the_newer(env, monkeypatch):
    real = audit.record
    state = {"first": True}

    def record(event):
        stored = real(event)
        if event.action == ACTION_ZONE_CONFIRMED and state["first"]:
            state["first"] = False  # A is inside its audit write: B edits a row and confirms the new table
            row = env.store.list_rows(env.zone)[0]
            review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="allowed"), BOB)
            review.confirm_zone(env.store, env.directory, env.vocab, env.zone, _table(env).pending_fingerprint, BOB)
        return stored
    monkeypatch.setattr("modules.audit.contract.record", record)
    with pytest.raises(ReviewRefused) as e:
        _confirm(env, actor=ALICE)
    assert _reason(e) == "superseded"
    c1, c2 = env.store.get_confirmation(1), env.store.get_confirmation(2)
    assert (c1.state, c2.state) == ("abandoned", "active")
    assert env.store.active_confirmation(env.zone).id == 2
    assert [r.status for r in env.store.snapshot(2)] == ["allowed"]
    abandoned = [x for x in audit.list_events(f"zone:{env.zone}", module="dalila_activities")
                 if x.action == ACTION_CONFIRMATION_ABANDONED]
    assert len(abandoned) == 1 and abandoned[0].details == {"zone_code": env.zone, "confirmation_id": 1}
    assert abandoned[0].actor == "alice" and abandoned[0].validation is None


def test_a_late_attempt_with_the_active_fingerprint_is_reported_already_confirmed(env):
    seen = _table(env).pending_fingerprint
    first = _confirm(env, fingerprint=seen)
    with pytest.raises(ReviewRefused) as e:  # same table again: the active fingerprint now differs only by row state
        _confirm(env, actor=BOB, fingerprint=seen)
    assert _reason(e) == "already_confirmed"
    assert env.store.active_confirmation(env.zone).id == first.id
    assert env.store.get_confirmation(2).state == "already_confirmed"


def test_not_pending_is_reported(env, monkeypatch):
    real_activate = env.store.activate_confirmation

    def twice(confirmation_id, current):
        real_activate(confirmation_id, current)
        return real_activate(confirmation_id, current)
    monkeypatch.setattr(env.store, "activate_confirmation", twice)
    with pytest.raises(ReviewRefused) as e:
        _confirm(env)
    assert _reason(e) == "not_pending"


def test_reconfirmation_supersedes_the_previous(env):
    first = _confirm(env)
    _add(env)
    second = _confirm(env, actor=BOB)
    assert env.store.get_confirmation(first.id).state == "superseded"
    assert env.store.active_confirmation(env.zone).id == second.id
    assert len(env.store.snapshot(second.id)) == 2
    assert _table(env).confirmation_current is True


def test_confirmation_turns_stale_when_a_document_or_the_vocabulary_changes(env):
    _confirm(env)
    assert _table(env).confirmation_current is True
    other = env.vocab.model_copy(update={"fingerprint": "moved"})
    assert review.get_zone_table(env.store, env.directory, other, env.zone).confirmation_current is False
    env.store.save_extraction(env.zone, 1, "cahier.pdf", "2" * 64, [(1, "text_layer", PAGE_1)], [], T0)
    assert _table(env).confirmation_current is False


def test_confirmation_is_not_current_when_a_document_is_read_after_it(env):
    for row in env.store.list_rows(env.zone):
        review.reject_row(env.store, row.id, row.version, ALICE)
    _confirm(env)
    assert _table(env).confirmation_current is True
    env.store.save_extraction(env.zone, 2, "annexe.pdf", "3" * 64, [(1, "text_layer", PAGE_1)], [], datetime.now(UTC))
    assert _table(env).confirmation_current is False


def test_edit_after_confirmation_keeps_the_snapshot_current_but_flags_the_edit(env):
    _confirm(env)
    table = _table(env)
    assert table.confirmation_current is True and table.edited_since_confirmation is False
    row = env.store.list_rows(env.zone)[0]
    review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="allowed"), ALICE)
    table = _table(env)
    assert table.confirmation_current is True and table.edited_since_confirmation is True
    assert [r.state for r in table.rows if r.id == row.id] == ["pending"]


def test_edited_since_confirmation_is_false_without_a_confirmation(env):
    assert _table(env).edited_since_confirmation is False
    row = env.store.list_rows(env.zone)[0]
    review.edit_row(env.store, env.vocab, row.id, row.version, RowChanges(status="allowed"), ALICE)
    assert _table(env).edited_since_confirmation is False


def _apply_cause(e, cause):
    if cause == "conflicting_rows":
        _add(e, quote=Q_CHEM, activity_id="chemical", status="allowed")
    elif cause == "unknown_activity":
        e.vocab = _vocab_without(e.vocab, "chemical")
    elif cause == "incomplete":
        e.directory.listed.append(ZoneDocumentRef(id=2, zone_code=e.zone, doc_type="Cahier_Charges", file_name="d.pdf"))
    elif cause == "superseded_rows":
        e.store.save_extraction(e.zone, 1, "cahier.pdf", "4" * 64, [(1, "text_layer", PAGE_1)], [], T0)


_CAUSE_ORDER = ["conflicting_rows", "unknown_activity", "incomplete", "superseded_rows"]  # apply rows before supersede


@pytest.mark.parametrize("causes, expected", [
    (("table_changed", "superseded_rows"), "table_changed"),
    (("superseded_rows", "conflicting_rows"), "superseded_rows:2"),
    (("superseded_rows", "incomplete"), "superseded_rows:1"),
    (("unknown_activity", "superseded_rows"), "superseded_rows:1"),
    (("unknown_activity", "conflicting_rows"), "unknown_activity:chemical"),
    (("conflicting_rows", "incomplete"), "conflicting_rows:chemical"),
    (("unknown_activity", "incomplete"), "unknown_activity:chemical"),
])
def test_confirm_reports_the_first_refusal_in_the_documented_order(env, causes, expected):
    for cause in sorted((c for c in causes if c != "table_changed"), key=_CAUSE_ORDER.index):
        _apply_cause(env, cause)
    fingerprint = "stale" if "table_changed" in causes else _table(env).pending_fingerprint
    with pytest.raises(ReviewRefused) as excinfo:
        review.confirm_zone(env.store, env.directory, env.vocab, env.zone, fingerprint, ALICE)
    assert _reason(excinfo) == expected


# ---------------------------------------------------------------- vocabulary re-read during confirmation

def _provider(*vocabs):
    queue = list(vocabs)

    def provide():
        return queue.pop(0) if len(queue) > 1 else queue[0]
    return provide


def _abandoned_entries(e):
    return [x for x in audit.list_events(f"zone:{e.zone}", module="dalila_activities")
            if x.action == ACTION_CONFIRMATION_ABANDONED]


def test_confirmation_rechecks_vocabulary_before_begin(env):
    expected = _table(env).pending_fingerprint
    moved = env.vocab.model_copy(update={"fingerprint": "moved"})
    with pytest.raises(ReviewRefused) as excinfo:
        review.confirm_zone(env.store, env.directory, env.vocab, env.zone, expected, ALICE,
                            current_vocabulary=_provider(moved))
    assert _reason(excinfo) == "table_changed"
    assert env.store.active_confirmation(env.zone) is None
    assert env.store.get_confirmation(1) is None  # no attempt was even recorded
    assert ACTION_ZONE_CONFIRMED not in _actions(env)


def test_confirmation_rechecks_vocabulary_before_activation(env):
    expected = _table(env).pending_fingerprint
    moved = env.vocab.model_copy(update={"fingerprint": "moved"})
    with pytest.raises(ReviewRefused) as excinfo:
        review.confirm_zone(env.store, env.directory, env.vocab, env.zone, expected, ALICE,
                            current_vocabulary=_provider(env.vocab, moved))
    assert _reason(excinfo) == "superseded"
    assert env.store.active_confirmation(env.zone) is None
    [abandoned] = _abandoned_entries(env)
    assert abandoned.actor == "alice"
    assert _actions(env).count(ACTION_CONFIRMATION_ABANDONED) == 1


def test_invalid_vocabulary_before_activation_abandons_attempt(env):
    expected = _table(env).pending_fingerprint
    calls = {"count": 0}

    def provider():
        calls["count"] += 1
        if calls["count"] == 1:
            return env.vocab
        raise ValueError("vocabulary refused: invalid YAML")

    with pytest.raises(ReviewRefused) as excinfo:
        review.confirm_zone(env.store, env.directory, env.vocab, env.zone, expected, ALICE,
                            current_vocabulary=provider)
    assert _reason(excinfo) == "superseded"
    assert env.store.active_confirmation(env.zone) is None
    [abandoned] = _abandoned_entries(env)
    assert abandoned.actor == "alice"
